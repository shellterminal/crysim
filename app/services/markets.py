from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import Settings
from app.enums import MarketStatus, SyncJobType, SyncState
from app.models import Asset, FeatureSnapshot, Market, MarketCandle, MarketConfig, MarketSyncSubscription, MarketTick, SyncRun
from app.schemas import MarketConfigureRequest, MarketPatchRequest
from app.services.coinbase import CoinbaseClientProtocol
from app.services.indicators import calculate_ema, calculate_rsi, calculate_volume_signal, infer_regime


def normalize_symbol(symbol: str) -> str:
    return symbol.upper().strip()


def market_request_key(source_exchange: str, base_asset: str, quote_asset: str, preferred_product_id: str | None) -> str:
    if preferred_product_id:
        return f"{source_exchange}:{preferred_product_id.upper()}"
    return f"{source_exchange}:{normalize_symbol(base_asset)}-{normalize_symbol(quote_asset)}"


def list_markets(
    session: Session,
    discovered_only: bool = False,
    base_asset: str | None = None,
    quote_asset: str | None = None,
    source_exchange: str | None = None,
    market_status: str | None = None,
) -> list[Market]:
    query = session.query(Market).order_by(Market.base_asset_symbol, Market.quote_asset_symbol)
    if discovered_only:
        query = query.filter(Market.status == MarketStatus.DISCOVERED.value)
    if base_asset:
        query = query.filter(Market.base_asset_symbol == normalize_symbol(base_asset))
    if quote_asset:
        query = query.filter(Market.quote_asset_symbol == normalize_symbol(quote_asset))
    if source_exchange:
        query = query.filter(Market.source_exchange == source_exchange.lower().strip())
    if market_status:
        query = query.filter(Market.status == market_status.strip())
    return query.all()


def latest_market_tick(session: Session, market_id: str) -> MarketTick | None:
    return (
        session.query(MarketTick)
        .filter(MarketTick.market_id == market_id)
        .order_by(MarketTick.observed_at.desc())
        .first()
    )


def latest_feature_snapshot(session: Session, market_id: str, timeframe: str) -> FeatureSnapshot | None:
    return (
        session.query(FeatureSnapshot)
        .filter(FeatureSnapshot.market_id == market_id, FeatureSnapshot.timeframe == timeframe)
        .order_by(FeatureSnapshot.observed_at.desc())
        .first()
    )


def create_sync_run(session: Session, job_type: str, reference_id: str | None = None, details: dict | None = None) -> SyncRun:
    run = SyncRun(job_type=job_type, reference_id=reference_id, state=SyncState.PENDING.value, details=details or {})
    session.add(run)
    session.flush()
    return run


def sync_products(session: Session, client: CoinbaseClientProtocol) -> dict[str, int]:
    products = client.list_products()
    existing_symbols = {symbol for (symbol,) in session.query(Asset.symbol).all()}
    discovered = 0
    updated = 0
    for item in products:
        for symbol in (normalize_symbol(item.base_currency_id), normalize_symbol(item.quote_currency_id)):
            if symbol not in existing_symbols:
                session.add(Asset(symbol=symbol, name=symbol, precision=8, is_seeded=False))
                existing_symbols.add(symbol)
        market = (
            session.query(Market)
            .filter(
                Market.source_exchange == "coinbase",
                Market.external_product_id == item.product_id,
            )
            .one_or_none()
        )
        if market is None:
            market = Market(
                source_exchange="coinbase",
                external_product_id=item.product_id,
                base_asset_symbol=normalize_symbol(item.base_currency_id),
                quote_asset_symbol=normalize_symbol(item.quote_currency_id),
            )
            session.add(market)
            discovered += 1
        else:
            updated += 1

        market.product_type = item.product_type
        market.is_disabled = item.is_disabled
        market.cancel_only = item.cancel_only
        market.limit_only = item.limit_only
        market.post_only = item.post_only
        if market.status == MarketStatus.REJECTED.value:
            market.status = MarketStatus.DISCOVERED.value
        market.last_synced_at = datetime.now(UTC)
    session.flush()
    return {"discovered": discovered, "updated": updated}


def configure_market(
    session: Session,
    settings: Settings,
    client: CoinbaseClientProtocol,
    payload: MarketConfigureRequest,
) -> MarketConfig:
    base_asset = normalize_symbol(payload.base_asset)
    quote_asset = normalize_symbol(payload.quote_asset)
    request_key = payload.request_key or market_request_key(
        payload.source_exchange,
        base_asset,
        quote_asset,
        payload.preferred_product_id,
    )
    config = session.query(MarketConfig).filter(MarketConfig.request_key == request_key).one_or_none()
    if config is not None:
        if config.state == MarketStatus.REJECTED.value:
            market = resolve_market(session, base_asset, quote_asset, payload.source_exchange, payload.preferred_product_id)
            if market is None:
                sync_products(session, client)
                market = resolve_market(session, base_asset, quote_asset, payload.source_exchange, payload.preferred_product_id)
            if market is not None:
                config.market_id = market.id
                config.state = MarketStatus.PENDING.value
                config.reason_code = None
                config.reason_detail = None
                config.desired_timeframes = payload.desired_timeframes or settings.default_timeframes
                config.sync_profile = payload.sync_profile
                config.paper_trading_enabled = payload.enable_paper_trading
                market.status = MarketStatus.PENDING.value
                market.paper_trading_enabled = payload.enable_paper_trading
                for timeframe in payload.desired_timeframes or settings.default_timeframes:
                    subscription = (
                        session.query(MarketSyncSubscription)
                        .filter(MarketSyncSubscription.market_id == market.id, MarketSyncSubscription.timeframe == timeframe)
                        .one_or_none()
                    )
                    if subscription is None:
                        session.add(
                            MarketSyncSubscription(
                                market_id=market.id,
                                timeframe=timeframe,
                                sync_profile=payload.sync_profile,
                                is_active=True,
                            )
                        )
                session.flush()
        return config

    market = resolve_market(session, base_asset, quote_asset, payload.source_exchange, payload.preferred_product_id)
    if market is None:
        sync_products(session, client)
        market = resolve_market(session, base_asset, quote_asset, payload.source_exchange, payload.preferred_product_id)

    state = MarketStatus.PENDING.value
    reason_code = None
    reason_detail = None
    if market is None:
        state = MarketStatus.REJECTED.value
        reason_code = "unsupported_pair"
        reason_detail = "The requested pair was not found in the synced Coinbase product catalog."

    config = MarketConfig(
        market_id=market.id if market else None,
        request_key=request_key,
        requested_by=payload.requested_by,
        base_asset_symbol=base_asset,
        quote_asset_symbol=quote_asset,
        source_exchange=payload.source_exchange,
        preferred_product_id=payload.preferred_product_id,
        desired_timeframes=payload.desired_timeframes or settings.default_timeframes,
        sync_profile=payload.sync_profile,
        paper_trading_enabled=payload.enable_paper_trading,
        state=state,
        reason_code=reason_code,
        reason_detail=reason_detail,
    )
    session.add(config)
    session.flush()

    if market is not None:
        market.status = MarketStatus.PENDING.value
        market.paper_trading_enabled = payload.enable_paper_trading
        for timeframe in payload.desired_timeframes or settings.default_timeframes:
            subscription = (
                session.query(MarketSyncSubscription)
                .filter(MarketSyncSubscription.market_id == market.id, MarketSyncSubscription.timeframe == timeframe)
                .one_or_none()
            )
            if subscription is None:
                session.add(
                    MarketSyncSubscription(
                        market_id=market.id,
                        timeframe=timeframe,
                        sync_profile=payload.sync_profile,
                        is_active=True,
                    )
                )
    session.flush()
    return config


def resolve_market(
    session: Session,
    base_asset: str,
    quote_asset: str,
    source_exchange: str,
    preferred_product_id: str | None,
) -> Market | None:
    query = session.query(Market).filter(Market.source_exchange == source_exchange)
    if preferred_product_id:
        return query.filter(Market.external_product_id == preferred_product_id.upper()).one_or_none()
    return (
        query.filter(Market.base_asset_symbol == base_asset, Market.quote_asset_symbol == quote_asset).one_or_none()
    )


def patch_market(session: Session, market: Market, payload: MarketPatchRequest) -> Market:
    if payload.status is not None:
        market.status = payload.status.value
        market.tradable = payload.status == MarketStatus.ENABLED
    if payload.paper_trading_enabled is not None:
        market.paper_trading_enabled = payload.paper_trading_enabled
    if payload.sync_profile is not None:
        for subscription in market.subscriptions:
            subscription.sync_profile = payload.sync_profile
    session.flush()
    return market


def activate_market(session: Session, settings: Settings, client: CoinbaseClientProtocol, market_id: str) -> Market:
    market = session.query(Market).filter(Market.id == market_id).one()
    ticker = client.get_ticker(market.external_product_id)
    session.add(
        MarketTick(
            market_id=market.id,
            observed_at=ticker.observed_at,
            last_price=ticker.price,
            bid_price=ticker.bid,
            ask_price=ticker.ask,
            volume_24h=ticker.volume_24h,
            source=market.source_exchange,
        )
    )
    session.flush()

    timeframes = [sub.timeframe for sub in market.subscriptions if sub.is_active] or settings.default_timeframes
    for timeframe in timeframes:
        candles = client.get_candles(market.external_product_id, timeframe)
        for candle in candles:
            existing = (
                session.query(MarketCandle)
                .filter(
                    MarketCandle.market_id == market.id,
                    MarketCandle.timeframe == timeframe,
                    MarketCandle.start_at == candle.start_at,
                )
                .one_or_none()
            )
            if existing is None:
                session.add(
                    MarketCandle(
                        market_id=market.id,
                        timeframe=timeframe,
                        start_at=candle.start_at,
                        open=candle.open,
                        high=candle.high,
                        low=candle.low,
                        close=candle.close,
                        volume=candle.volume,
                        source=market.source_exchange,
                    )
                )
        session.flush()
        compute_features(session, market.id, timeframe)

    fresh_after = datetime.now(UTC) - timedelta(seconds=settings.market_freshness_seconds)
    latest_tick = latest_market_tick(session, market.id)
    market.last_synced_at = datetime.now(UTC)
    market.tradable = latest_tick is not None and latest_tick.observed_at >= fresh_after and not market.is_disabled
    market.status = MarketStatus.ENABLED.value if market.tradable else MarketStatus.PENDING.value
    market.paper_trading_enabled = True

    config = (
        session.query(MarketConfig)
        .filter(MarketConfig.market_id == market.id)
        .order_by(MarketConfig.created_at.desc())
        .first()
    )
    if config is not None:
        config.state = market.status
        config.reason_code = None
        config.reason_detail = None
    session.flush()
    return market


def compute_features(session: Session, market_id: str, timeframe: str) -> FeatureSnapshot | None:
    candles = (
        session.query(MarketCandle)
        .filter(MarketCandle.market_id == market_id, MarketCandle.timeframe == timeframe)
        .order_by(MarketCandle.start_at.asc())
        .all()
    )
    if len(candles) < 5:
        return None
    closes = [Decimal(candle.close) for candle in candles]
    volumes = [Decimal(candle.volume) for candle in candles]
    ema_fast = calculate_ema(closes[-20:], 9)
    ema_slow = calculate_ema(closes[-20:], 21)
    rsi = calculate_rsi(closes[-20:])
    volume_signal = calculate_volume_signal(volumes[-5:])
    regime = infer_regime(ema_fast, ema_slow, rsi)

    observed_at = candles[-1].start_at
    snapshot = (
        session.query(FeatureSnapshot)
        .filter(
            FeatureSnapshot.market_id == market_id,
            FeatureSnapshot.timeframe == timeframe,
            FeatureSnapshot.observed_at == observed_at,
        )
        .one_or_none()
    )
    if snapshot is None:
        snapshot = FeatureSnapshot(market_id=market_id, timeframe=timeframe, observed_at=observed_at)
        session.add(snapshot)
    snapshot.ema_fast = ema_fast
    snapshot.ema_slow = ema_slow
    snapshot.rsi = rsi
    snapshot.volume_signal = volume_signal
    snapshot.regime = regime
    snapshot.payload = {
        "close": str(closes[-1]),
        "candle_count": len(candles),
    }
    session.flush()
    return snapshot


def market_status_payload(session: Session, settings: Settings, market: Market) -> dict:
    tick = latest_market_tick(session, market.id)
    feature = latest_feature_snapshot(session, market.id, "1m")
    fresh_cutoff = datetime.now(UTC) - timedelta(seconds=settings.market_freshness_seconds)
    return {
        "market": market,
        "fresh": tick is not None and tick.observed_at >= fresh_cutoff,
        "latest_tick": tick,
        "latest_feature": feature,
        "subscriptions": market.subscriptions,
        "configs": market.configs,
    }


def recent_sync_runs(session: Session, limit: int = 10) -> list[SyncRun]:
    return session.query(SyncRun).order_by(SyncRun.started_at.desc()).limit(limit).all()


def count_enabled_markets(session: Session) -> int:
    return session.query(func.count(Market.id)).filter(Market.status == MarketStatus.ENABLED.value).scalar() or 0
