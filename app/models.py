import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.enums import LedgerTransactionType, MarketStatus, OrderSide, OrderStatus, ReviewKind, SourceExchange, SyncJobType, SyncState


def utcnow() -> datetime:
    return datetime.now(UTC)


class Asset(Base):
    __tablename__ = "assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128))
    precision: Mapped[int] = mapped_column(Integer, default=8)
    is_seeded: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Market(Base):
    __tablename__ = "markets"
    __table_args__ = (
        UniqueConstraint("source_exchange", "external_product_id", name="uq_market_source_external_product"),
        Index("ix_market_symbols", "base_asset_symbol", "quote_asset_symbol"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    source_exchange: Mapped[str] = mapped_column(String(32), default=SourceExchange.COINBASE.value)
    external_product_id: Mapped[str] = mapped_column(String(64))
    base_asset_symbol: Mapped[str] = mapped_column(String(16), index=True)
    quote_asset_symbol: Mapped[str] = mapped_column(String(16), index=True)
    product_type: Mapped[str] = mapped_column(String(32), default="SPOT")
    status: Mapped[str] = mapped_column(String(32), default=MarketStatus.DISCOVERED.value, index=True)
    tradable: Mapped[bool] = mapped_column(Boolean, default=False)
    paper_trading_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    is_disabled: Mapped[bool] = mapped_column(Boolean, default=False)
    cancel_only: Mapped[bool] = mapped_column(Boolean, default=False)
    limit_only: Mapped[bool] = mapped_column(Boolean, default=False)
    post_only: Mapped[bool] = mapped_column(Boolean, default=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    configs: Mapped[list["MarketConfig"]] = relationship(back_populates="market")
    subscriptions: Mapped[list["MarketSyncSubscription"]] = relationship(back_populates="market")


class MarketConfig(Base):
    __tablename__ = "market_configs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    market_id: Mapped[str | None] = mapped_column(ForeignKey("markets.id"), nullable=True, index=True)
    request_key: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    requested_by: Mapped[str] = mapped_column(String(128), default="agent")
    base_asset_symbol: Mapped[str] = mapped_column(String(16))
    quote_asset_symbol: Mapped[str] = mapped_column(String(16))
    source_exchange: Mapped[str] = mapped_column(String(32), default=SourceExchange.COINBASE.value)
    preferred_product_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    desired_timeframes: Mapped[list[str]] = mapped_column(JSON, default=list)
    sync_profile: Mapped[str] = mapped_column(String(32), default="standard")
    paper_trading_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    state: Mapped[str] = mapped_column(String(32), default=MarketStatus.PENDING.value, index=True)
    reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    market: Mapped[Market | None] = relationship(back_populates="configs")


class MarketSyncSubscription(Base):
    __tablename__ = "market_sync_subscriptions"
    __table_args__ = (UniqueConstraint("market_id", "timeframe", name="uq_subscription_market_timeframe"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    market_id: Mapped[str] = mapped_column(ForeignKey("markets.id"), index=True)
    timeframe: Mapped[str] = mapped_column(String(16))
    sync_profile: Mapped[str] = mapped_column(String(32), default="standard")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_backfill_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    market: Mapped[Market] = relationship(back_populates="subscriptions")


class MarketTick(Base):
    __tablename__ = "market_ticks"
    __table_args__ = (Index("ix_market_tick_market_ts", "market_id", "observed_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    market_id: Mapped[str] = mapped_column(ForeignKey("markets.id"), index=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_price: Mapped[Decimal] = mapped_column(Numeric(24, 12))
    bid_price: Mapped[Decimal] = mapped_column(Numeric(24, 12))
    ask_price: Mapped[Decimal] = mapped_column(Numeric(24, 12))
    volume_24h: Mapped[Decimal] = mapped_column(Numeric(24, 12), default=Decimal("0"))
    source: Mapped[str] = mapped_column(String(32), default=SourceExchange.COINBASE.value)


class MarketCandle(Base):
    __tablename__ = "market_candles"
    __table_args__ = (UniqueConstraint("market_id", "timeframe", "start_at", name="uq_market_candle"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    market_id: Mapped[str] = mapped_column(ForeignKey("markets.id"), index=True)
    timeframe: Mapped[str] = mapped_column(String(16), index=True)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    open: Mapped[Decimal] = mapped_column(Numeric(24, 12))
    high: Mapped[Decimal] = mapped_column(Numeric(24, 12))
    low: Mapped[Decimal] = mapped_column(Numeric(24, 12))
    close: Mapped[Decimal] = mapped_column(Numeric(24, 12))
    volume: Mapped[Decimal] = mapped_column(Numeric(24, 12), default=Decimal("0"))
    source: Mapped[str] = mapped_column(String(32), default=SourceExchange.COINBASE.value)


class FeatureSnapshot(Base):
    __tablename__ = "feature_snapshots"
    __table_args__ = (UniqueConstraint("market_id", "timeframe", "observed_at", name="uq_feature_snapshot"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    market_id: Mapped[str] = mapped_column(ForeignKey("markets.id"), index=True)
    timeframe: Mapped[str] = mapped_column(String(16), index=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ema_fast: Mapped[Decimal] = mapped_column(Numeric(24, 12))
    ema_slow: Mapped[Decimal] = mapped_column(Numeric(24, 12))
    rsi: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    volume_signal: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    regime: Mapped[str] = mapped_column(String(32), default="neutral")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)


class SyncRun(Base):
    __tablename__ = "sync_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    job_type: Mapped[str] = mapped_column(String(32), default=SyncJobType.PRODUCT_SYNC.value, index=True)
    state: Mapped[str] = mapped_column(String(32), default=SyncState.PENDING.value, index=True)
    reference_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Wallet(Base):
    __tablename__ = "wallets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(128), unique=True)
    owner_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LedgerTransaction(Base):
    __tablename__ = "ledger_transactions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    wallet_id: Mapped[str | None] = mapped_column(ForeignKey("wallets.id"), nullable=True, index=True)
    market_id: Mapped[str | None] = mapped_column(ForeignKey("markets.id"), nullable=True, index=True)
    transaction_type: Mapped[str] = mapped_column(String(32), default=LedgerTransactionType.ADJUSTMENT.value)
    reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    transaction_id: Mapped[str] = mapped_column(ForeignKey("ledger_transactions.id"), index=True)
    wallet_id: Mapped[str | None] = mapped_column(ForeignKey("wallets.id"), nullable=True, index=True)
    asset_symbol: Mapped[str] = mapped_column(String(16), index=True)
    account_ref: Mapped[str] = mapped_column(String(64))
    amount: Mapped[Decimal] = mapped_column(Numeric(24, 12))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Position(Base):
    __tablename__ = "positions"
    __table_args__ = (UniqueConstraint("wallet_id", "market_id", name="uq_position_wallet_market"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    wallet_id: Mapped[str] = mapped_column(ForeignKey("wallets.id"), index=True)
    market_id: Mapped[str] = mapped_column(ForeignKey("markets.id"), index=True)
    base_asset_symbol: Mapped[str] = mapped_column(String(16))
    quote_asset_symbol: Mapped[str] = mapped_column(String(16))
    quantity: Mapped[Decimal] = mapped_column(Numeric(24, 12), default=Decimal("0"))
    avg_entry_price: Mapped[Decimal] = mapped_column(Numeric(24, 12), default=Decimal("0"))
    cost_basis_quote: Mapped[Decimal] = mapped_column(Numeric(24, 12), default=Decimal("0"))
    realized_pnl_quote: Mapped[Decimal] = mapped_column(Numeric(24, 12), default=Decimal("0"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    wallet_id: Mapped[str] = mapped_column(ForeignKey("wallets.id"), index=True)
    market_id: Mapped[str] = mapped_column(ForeignKey("markets.id"), index=True)
    side: Mapped[str] = mapped_column(String(16), default=OrderSide.BUY.value)
    order_type: Mapped[str] = mapped_column(String(16), default="market")
    status: Mapped[str] = mapped_column(String(32), default=OrderStatus.PREVIEW.value)
    base_size: Mapped[Decimal] = mapped_column(Numeric(24, 12), default=Decimal("0"))
    quote_size: Mapped[Decimal] = mapped_column(Numeric(24, 12), default=Decimal("0"))
    price: Mapped[Decimal] = mapped_column(Numeric(24, 12), default=Decimal("0"))
    fee_amount: Mapped[Decimal] = mapped_column(Numeric(24, 12), default=Decimal("0"))
    fee_asset_symbol: Mapped[str] = mapped_column(String(16), default="USD")
    slippage_bps: Mapped[int] = mapped_column(Integer, default=0)
    requested_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Fill(Base):
    __tablename__ = "fills"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    market_id: Mapped[str] = mapped_column(ForeignKey("markets.id"), index=True)
    price: Mapped[Decimal] = mapped_column(Numeric(24, 12))
    base_size: Mapped[Decimal] = mapped_column(Numeric(24, 12))
    quote_size: Mapped[Decimal] = mapped_column(Numeric(24, 12))
    fee_amount: Mapped[Decimal] = mapped_column(Numeric(24, 12), default=Decimal("0"))
    fee_asset_symbol: Mapped[str] = mapped_column(String(16))
    slippage_bps: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PnlEvent(Base):
    __tablename__ = "pnl_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    wallet_id: Mapped[str] = mapped_column(ForeignKey("wallets.id"), index=True)
    market_id: Mapped[str] = mapped_column(ForeignKey("markets.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(32), default="realized")
    amount_quote: Mapped[Decimal] = mapped_column(Numeric(24, 12))
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AgentRun(Base):
    __tablename__ = "agent_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    agent_name: Mapped[str] = mapped_column(String(128))
    cadence: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AgentDecision(Base):
    __tablename__ = "agent_decisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    agent_run_id: Mapped[str | None] = mapped_column(ForeignKey("agent_runs.id"), nullable=True, index=True)
    market_id: Mapped[str | None] = mapped_column(ForeignKey("markets.id"), nullable=True, index=True)
    wallet_id: Mapped[str | None] = mapped_column(ForeignKey("wallets.id"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(32))
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    reason_codes: Mapped[list[str]] = mapped_column(JSON, default=list)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RiskReview(Base):
    __tablename__ = "risk_reviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    agent_run_id: Mapped[str | None] = mapped_column(ForeignKey("agent_runs.id"), nullable=True, index=True)
    market_id: Mapped[str | None] = mapped_column(ForeignKey("markets.id"), nullable=True, index=True)
    wallet_id: Mapped[str | None] = mapped_column(ForeignKey("wallets.id"), nullable=True, index=True)
    verdict: Mapped[str] = mapped_column(String(32))
    approved_size: Mapped[Decimal | None] = mapped_column(Numeric(24, 12), nullable=True)
    reason_codes: Mapped[list[str]] = mapped_column(JSON, default=list)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class StrategicReview(Base):
    __tablename__ = "strategic_reviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    kind: Mapped[str] = mapped_column(String(32), default=ReviewKind.STRATEGIC.value)
    summary: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PostmortemReport(Base):
    __tablename__ = "postmortem_reports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    summary: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class MarketAlert(Base):
    __tablename__ = "market_alerts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    market_id: Mapped[str | None] = mapped_column(ForeignKey("markets.id"), nullable=True, index=True)
    wallet_id: Mapped[str | None] = mapped_column(ForeignKey("wallets.id"), nullable=True, index=True)
    side: Mapped[str] = mapped_column(String(16))
    conviction: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    title: Mapped[str] = mapped_column(String(160))
    message: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FeeSchedule(Base):
    __tablename__ = "fee_schedules"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    source_exchange: Mapped[str] = mapped_column(String(32), default=SourceExchange.COINBASE.value, index=True)
    market_id: Mapped[str | None] = mapped_column(ForeignKey("markets.id"), nullable=True, index=True)
    maker_bps: Mapped[int] = mapped_column(Integer, default=0)
    taker_bps: Mapped[int] = mapped_column(Integer, default=60)
    source: Mapped[str] = mapped_column(String(32), default="seed_default")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SlippageModel(Base):
    __tablename__ = "slippage_models"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    market_id: Mapped[str | None] = mapped_column(ForeignKey("markets.id"), nullable=True, index=True)
    source_exchange: Mapped[str] = mapped_column(String(32), default=SourceExchange.COINBASE.value, index=True)
    bps: Mapped[int] = mapped_column(Integer, default=8)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ConfigVersion(Base):
    __tablename__ = "config_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    scope: Mapped[str] = mapped_column(String(64), index=True)
    key: Mapped[str] = mapped_column(String(128), index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
