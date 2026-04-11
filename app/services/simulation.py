from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import Settings
from app.enums import LedgerTransactionType, MarketStatus, OrderSide, OrderStatus
from app.models import Fill, FeeSchedule, LedgerEntry, LedgerTransaction, Market, Order, PnlEvent, Position, SlippageModel, Wallet
from app.schemas import DepositRequest, OrderPreviewRequest
from app.services.markets import latest_market_tick


def list_wallets(session: Session) -> list[Wallet]:
    return session.query(Wallet).order_by(Wallet.created_at.desc()).all()


def wallet_balances(session: Session, wallet_id: str) -> list[dict[str, Decimal | str]]:
    rows = (
        session.query(LedgerEntry.asset_symbol, func.coalesce(func.sum(LedgerEntry.amount), 0))
        .filter(LedgerEntry.wallet_id == wallet_id)
        .group_by(LedgerEntry.asset_symbol)
        .all()
    )
    return [{"asset_symbol": asset_symbol, "amount": amount} for asset_symbol, amount in rows]


def list_wallet_summaries(session: Session) -> list[dict]:
    wallets = list_wallets(session)
    balance_rows = (
        session.query(
            LedgerEntry.wallet_id,
            LedgerEntry.asset_symbol,
            func.coalesce(func.sum(LedgerEntry.amount), 0),
        )
        .filter(LedgerEntry.wallet_id.is_not(None))
        .group_by(LedgerEntry.wallet_id, LedgerEntry.asset_symbol)
        .all()
    )
    balances_by_wallet: dict[str, list[dict[str, Decimal | str]]] = {}
    for wallet_id, asset_symbol, amount in balance_rows:
        balances_by_wallet.setdefault(wallet_id, []).append({"asset_symbol": asset_symbol, "amount": amount})
    return [
        {
            "id": wallet.id,
            "name": wallet.name,
            "owner_ref": wallet.owner_ref,
            "created_at": wallet.created_at,
            "balances": balances_by_wallet.get(wallet.id, []),
        }
        for wallet in wallets
    ]


def wallet_positions(session: Session, wallet_id: str, open_only: bool = False) -> list[Position]:
    query = session.query(Position).filter(Position.wallet_id == wallet_id).order_by(Position.updated_at.desc())
    if open_only:
        query = query.filter(Position.quantity > 0)
    return query.all()


def balance_for_asset(session: Session, wallet_id: str, asset_symbol: str) -> Decimal:
    value = (
        session.query(func.coalesce(func.sum(LedgerEntry.amount), 0))
        .filter(LedgerEntry.wallet_id == wallet_id, LedgerEntry.asset_symbol == asset_symbol)
        .scalar()
    )
    return Decimal(value or 0)


def create_wallet(session: Session, name: str, owner_ref: str | None) -> Wallet:
    wallet = Wallet(name=name, owner_ref=owner_ref)
    session.add(wallet)
    session.flush()
    return wallet


def deposit_to_wallet(session: Session, wallet_id: str, payload: DepositRequest) -> LedgerTransaction:
    wallet = session.query(Wallet).filter(Wallet.id == wallet_id).one_or_none()
    if wallet is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="wallet_not_found")
    transaction = LedgerTransaction(
        wallet_id=wallet_id,
        transaction_type=LedgerTransactionType.DEPOSIT.value,
        reference=payload.reference,
        idempotency_key=f"deposit:{wallet_id}:{payload.reference}",
        metadata_json=payload.metadata,
    )
    session.add(transaction)
    session.flush()
    session.add_all(
        [
            LedgerEntry(transaction_id=transaction.id, wallet_id=wallet_id, asset_symbol=payload.asset_symbol.upper(), account_ref="wallet", amount=payload.amount),
            LedgerEntry(transaction_id=transaction.id, wallet_id=None, asset_symbol=payload.asset_symbol.upper(), account_ref="external_funding", amount=-payload.amount),
        ]
    )
    session.flush()
    return transaction


def resolve_fee_bps(session: Session, market_id: str | None, source_exchange: str) -> int:
    specific = (
        session.query(FeeSchedule)
        .filter(FeeSchedule.market_id == market_id, FeeSchedule.active.is_(True))
        .order_by(FeeSchedule.effective_at.desc())
        .first()
    )
    if specific:
        return specific.taker_bps
    default = (
        session.query(FeeSchedule)
        .filter(FeeSchedule.market_id.is_(None), FeeSchedule.source_exchange == source_exchange, FeeSchedule.active.is_(True))
        .order_by(FeeSchedule.effective_at.desc())
        .first()
    )
    return default.taker_bps if default else 0


def resolve_slippage_bps(session: Session, market_id: str | None, source_exchange: str, fallback: int) -> int:
    specific = (
        session.query(SlippageModel)
        .filter(SlippageModel.market_id == market_id, SlippageModel.active.is_(True))
        .order_by(SlippageModel.effective_at.desc())
        .first()
    )
    if specific:
        return specific.bps
    default = (
        session.query(SlippageModel)
        .filter(SlippageModel.market_id.is_(None), SlippageModel.source_exchange == source_exchange, SlippageModel.active.is_(True))
        .order_by(SlippageModel.effective_at.desc())
        .first()
    )
    return default.bps if default else fallback


def preview_order(session: Session, settings: Settings, payload: OrderPreviewRequest) -> Order:
    market = session.query(Market).filter(Market.id == payload.market_id).one_or_none()
    wallet = session.query(Wallet).filter(Wallet.id == payload.wallet_id).one_or_none()
    if market is None or wallet is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="wallet_or_market_not_found")
    if market.status != MarketStatus.ENABLED.value or not market.tradable or not market.paper_trading_enabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="market_not_tradable")
    tick = latest_market_tick(session, market.id)
    if tick is None or tick.observed_at < datetime.now(UTC) - timedelta(seconds=settings.market_freshness_seconds):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="stale_market_data")
    if (payload.base_size is None) == (payload.quote_size is None):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="exactly_one_size_required")

    slippage_bps = resolve_slippage_bps(session, market.id, market.source_exchange, settings.default_slippage_bps)
    fee_bps = resolve_fee_bps(session, market.id, market.source_exchange)
    price = tick.ask_price if payload.side == OrderSide.BUY else tick.bid_price
    fill_price = price * (Decimal("1") + Decimal(slippage_bps) / Decimal("10000")) if payload.side == OrderSide.BUY else price * (Decimal("1") - Decimal(slippage_bps) / Decimal("10000"))
    fill_price = fill_price.quantize(Decimal("0.000000000001"))
    if payload.base_size is not None:
        base_size = payload.base_size
        quote_size = (base_size * fill_price).quantize(Decimal("0.000000000001"))
    else:
        quote_size = payload.quote_size or Decimal("0")
        base_size = (quote_size / fill_price).quantize(Decimal("0.000000000001"))
    fee_amount = (quote_size * Decimal(fee_bps) / Decimal("10000")).quantize(Decimal("0.000000000001"))

    order = Order(
        id=str(uuid.uuid4()),
        wallet_id=wallet.id,
        market_id=market.id,
        side=payload.side.value,
        order_type="market",
        status=OrderStatus.PREVIEW.value,
        base_size=base_size,
        quote_size=quote_size,
        price=fill_price,
        fee_amount=fee_amount,
        fee_asset_symbol=market.quote_asset_symbol,
        slippage_bps=slippage_bps,
        requested_by=payload.requested_by,
        idempotency_key=payload.idempotency_key,
        created_at=datetime.now(UTC),
    )
    return order


def execute_order(session: Session, settings: Settings, payload: OrderPreviewRequest) -> Order:
    existing = None
    if payload.idempotency_key:
        existing = session.query(Order).filter(Order.idempotency_key == payload.idempotency_key).one_or_none()
        if existing is not None:
            return existing

    order = preview_order(session, settings, payload)
    market = session.query(Market).filter(Market.id == order.market_id).one()
    quote_balance = balance_for_asset(session, order.wallet_id, market.quote_asset_symbol)
    base_balance = balance_for_asset(session, order.wallet_id, market.base_asset_symbol)

    if order.side == OrderSide.BUY.value:
        total_quote_needed = order.quote_size + order.fee_amount
        if quote_balance < total_quote_needed:
            order.status = OrderStatus.REJECTED.value
            order.rejection_reason = "insufficient_quote_balance"
            session.add(order)
            session.flush()
            return order
    else:
        if base_balance < order.base_size:
            order.status = OrderStatus.REJECTED.value
            order.rejection_reason = "insufficient_base_balance"
            session.add(order)
            session.flush()
            return order

    order.status = OrderStatus.FILLED.value
    session.add(order)
    session.flush()

    trade_tx = LedgerTransaction(
        wallet_id=order.wallet_id,
        market_id=order.market_id,
        transaction_type=LedgerTransactionType.TRADE.value,
        reference=order.id,
        idempotency_key=f"trade:{order.id}",
        metadata_json={"side": order.side, "price": str(order.price)},
    )
    fee_tx = LedgerTransaction(
        wallet_id=order.wallet_id,
        market_id=order.market_id,
        transaction_type=LedgerTransactionType.FEE.value,
        reference=order.id,
        idempotency_key=f"fee:{order.id}",
        metadata_json={"side": order.side},
    )
    session.add_all([trade_tx, fee_tx])
    session.flush()

    if order.side == OrderSide.BUY.value:
        session.add_all(
            [
                LedgerEntry(transaction_id=trade_tx.id, wallet_id=order.wallet_id, asset_symbol=market.quote_asset_symbol, account_ref="wallet", amount=-order.quote_size),
                LedgerEntry(transaction_id=trade_tx.id, wallet_id=order.wallet_id, asset_symbol=market.base_asset_symbol, account_ref="wallet", amount=order.base_size),
                LedgerEntry(transaction_id=trade_tx.id, wallet_id=None, asset_symbol=market.quote_asset_symbol, account_ref="external_market", amount=order.quote_size),
                LedgerEntry(transaction_id=trade_tx.id, wallet_id=None, asset_symbol=market.base_asset_symbol, account_ref="external_market", amount=-order.base_size),
                LedgerEntry(transaction_id=fee_tx.id, wallet_id=order.wallet_id, asset_symbol=market.quote_asset_symbol, account_ref="wallet", amount=-order.fee_amount),
                LedgerEntry(transaction_id=fee_tx.id, wallet_id=None, asset_symbol=market.quote_asset_symbol, account_ref="fee_revenue", amount=order.fee_amount),
            ]
        )
        position = session.query(Position).filter(Position.wallet_id == order.wallet_id, Position.market_id == order.market_id).one_or_none()
        if position is None:
            position = Position(
                wallet_id=order.wallet_id,
                market_id=order.market_id,
                base_asset_symbol=market.base_asset_symbol,
                quote_asset_symbol=market.quote_asset_symbol,
            )
            session.add(position)
            session.flush()
        new_cost_basis = position.cost_basis_quote + order.quote_size + order.fee_amount
        new_quantity = position.quantity + order.base_size
        position.quantity = new_quantity
        position.cost_basis_quote = new_cost_basis
        position.avg_entry_price = (new_cost_basis / new_quantity).quantize(Decimal("0.000000000001")) if new_quantity else Decimal("0")
    else:
        session.add_all(
            [
                LedgerEntry(transaction_id=trade_tx.id, wallet_id=order.wallet_id, asset_symbol=market.base_asset_symbol, account_ref="wallet", amount=-order.base_size),
                LedgerEntry(transaction_id=trade_tx.id, wallet_id=order.wallet_id, asset_symbol=market.quote_asset_symbol, account_ref="wallet", amount=order.quote_size),
                LedgerEntry(transaction_id=trade_tx.id, wallet_id=None, asset_symbol=market.base_asset_symbol, account_ref="external_market", amount=order.base_size),
                LedgerEntry(transaction_id=trade_tx.id, wallet_id=None, asset_symbol=market.quote_asset_symbol, account_ref="external_market", amount=-order.quote_size),
                LedgerEntry(transaction_id=fee_tx.id, wallet_id=order.wallet_id, asset_symbol=market.quote_asset_symbol, account_ref="wallet", amount=-order.fee_amount),
                LedgerEntry(transaction_id=fee_tx.id, wallet_id=None, asset_symbol=market.quote_asset_symbol, account_ref="fee_revenue", amount=order.fee_amount),
            ]
        )
        position = session.query(Position).filter(Position.wallet_id == order.wallet_id, Position.market_id == order.market_id).one_or_none()
        if position is None or position.quantity < order.base_size:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="position_not_found")
        average_cost = position.avg_entry_price
        realized_pnl = order.quote_size - order.fee_amount - (average_cost * order.base_size)
        position.quantity -= order.base_size
        position.cost_basis_quote -= average_cost * order.base_size
        position.realized_pnl_quote += realized_pnl
        if position.quantity <= 0:
            position.quantity = Decimal("0")
            position.cost_basis_quote = Decimal("0")
            position.avg_entry_price = Decimal("0")
        session.add(
            PnlEvent(
                wallet_id=order.wallet_id,
                market_id=order.market_id,
                event_type="realized",
                amount_quote=realized_pnl,
                details={"order_id": order.id},
            )
        )

    session.add(
        Fill(
            order_id=order.id,
            market_id=order.market_id,
            price=order.price,
            base_size=order.base_size,
            quote_size=order.quote_size,
            fee_amount=order.fee_amount,
            fee_asset_symbol=order.fee_asset_symbol,
            slippage_bps=order.slippage_bps,
        )
    )
    session.flush()
    return order
