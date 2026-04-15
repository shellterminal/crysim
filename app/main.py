from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request, Response, status
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from prometheus_fastapi_instrumentator import Instrumentator
from sqlalchemy.orm import Session

from app.auth import ApiKeyDependency, require_ops_cookie
from app.config import Settings, get_settings
from app.db import create_session_factory
from app.dependencies import DbSession
from app.models import AgentDecision, AgentRun, Fill, Market, MarketAlert, MarketCandle, Order, PnlEvent, PostmortemReport, Position, RiskReview, StrategicReview, SyncRun, Wallet
from app.schemas import (
    AgentDecisionRequest,
    AgentRunRequest,
    BalanceResponse,
    DepositRequest,
    MarketAlertRequest,
    MarketConfigResponse,
    MarketConfigureRequest,
    MarketPatchRequest,
    MarketResponse,
    OrderPreviewRequest,
    OrderResponse,
    PositionResponse,
    ReviewRequest,
    RiskReviewRequest,
    WalletCreateRequest,
    WalletResponse,
    WalletSummaryResponse,
)
from app.services.bootstrap import initialize_database
from app.services.coinbase import CoinbaseClientProtocol, CoinbasePublicClient, MockCoinbaseClient
from app.services.markets import (
    activate_market,
    configure_market,
    count_enabled_markets,
    create_sync_run,
    latest_feature_snapshot,
    latest_market_tick,
    list_markets,
    market_status_payload,
    patch_market,
    recent_sync_runs,
    sync_products,
)
from app.services.queue import JobQueue
from app.services.simulation import (
    create_wallet,
    deposit_to_wallet,
    execute_order,
    list_wallet_summaries,
    preview_order,
    wallet_balances,
    wallet_positions,
)


TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


def build_coinbase_client(settings: Settings) -> CoinbaseClientProtocol:
    if settings.app_env == "test":
        return MockCoinbaseClient()
    return CoinbasePublicClient(settings.coinbase_api_base_url, bearer_token=settings.coinbase_bearer_token)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings: Settings = app.state.settings
    initialize_database(app.state.session_factory, settings)
    yield


def create_app(settings: Settings | None = None, coinbase_client: CoinbaseClientProtocol | None = None) -> FastAPI:
    settings = settings or get_settings()
    session_factory = create_session_factory(settings)
    app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.coinbase_client = coinbase_client or build_coinbase_client(settings)

    if settings.prometheus_enabled:
        Instrumentator().instrument(app)

    register_routes(app)
    return app


def dispatch_sync_job(app: FastAPI, sync_run_id: str | None = None) -> None:
    settings: Settings = app.state.settings
    if settings.run_jobs_inline:
        session = app.state.session_factory()
        try:
            if sync_run_id:
                sync_run = session.query(SyncRun).filter(SyncRun.id == sync_run_id).one()
                sync_run.state = "running"
            result = sync_products(session, app.state.coinbase_client)
            if sync_run_id:
                sync_run.state = "succeeded"
                sync_run.finished_at = datetime.now(UTC)
                sync_run.details = result
            session.commit()
        finally:
            session.close()
        return
    JobQueue(settings).enqueue_sync({"sync_run_id": sync_run_id})


def dispatch_activation_job(app: FastAPI, market_id: str) -> None:
    settings: Settings = app.state.settings
    if settings.run_jobs_inline:
        session = app.state.session_factory()
        try:
            activate_market(session, settings, app.state.coinbase_client, market_id)
            session.commit()
        finally:
            session.close()
        return
    JobQueue(settings).enqueue_activation({"market_id": market_id})


def register_routes(app: FastAPI) -> None:
    @app.get("/health/live", include_in_schema=False)
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", include_in_schema=False)
    def ready() -> dict[str, str]:
        return {"status": "ready"}

    @app.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return PlainTextResponse(generate_latest().decode("utf-8"), media_type=CONTENT_TYPE_LATEST)

    @app.post("/ops/login", include_in_schema=False)
    def ops_login(request: Request, api_key: str = Form(...)) -> Response:
        if api_key != request.app.state.settings.app_api_key:
            return HTMLResponse("invalid api key", status_code=status.HTTP_401_UNAUTHORIZED)
        response = RedirectResponse(url="/ops", status_code=status.HTTP_303_SEE_OTHER)
        response.set_cookie(request.app.state.settings.ops_cookie_name, api_key, httponly=True)
        return response

    @app.get("/ops/login", response_class=HTMLResponse, include_in_schema=False)
    def ops_login_form(request: Request) -> HTMLResponse:
        return TEMPLATES.TemplateResponse(request, "ops_login.html", {})

    @app.get("/ops", response_class=HTMLResponse, include_in_schema=False)
    def ops_dashboard(
        request: Request,
        _ops_key: str = Depends(require_ops_cookie),
        session: Session = DbSession,
    ) -> HTMLResponse:
        positions = session.query(Position).order_by(Position.updated_at.desc()).limit(20).all()
        fills = session.query(Fill).order_by(Fill.created_at.desc()).limit(20).all()
        markets = session.query(Market).order_by(Market.updated_at.desc()).limit(30).all()
        return TEMPLATES.TemplateResponse(
            request,
            "ops.html",
            {
                "positions": positions,
                "fills": fills,
                "sync_runs": recent_sync_runs(session, limit=10),
                "markets": markets,
                "enabled_market_count": count_enabled_markets(session),
            },
        )

    @app.get(f"{app.state.settings.api_prefix}/markets", response_model=list[MarketResponse], dependencies=[ApiKeyDependency])
    def api_list_markets(
        base_asset: str | None = None,
        quote_asset: str | None = None,
        source_exchange: str | None = None,
        market_status: str | None = Query(default=None, alias="status"),
        session: Session = DbSession,
    ) -> list[Market]:
        return list_markets(
            session,
            base_asset=base_asset,
            quote_asset=quote_asset,
            source_exchange=source_exchange,
            market_status=market_status,
        )

    @app.get(f"{app.state.settings.api_prefix}/markets/discovered", response_model=list[MarketResponse], dependencies=[ApiKeyDependency])
    def api_list_discovered_markets(session: Session = DbSession) -> list[Market]:
        return list_markets(session, discovered_only=True)

    @app.post(f"{app.state.settings.api_prefix}/markets/sync", dependencies=[ApiKeyDependency])
    def api_sync_markets(request: Request, session: Session = DbSession) -> dict:
        run = create_sync_run(session, "product_sync")
        if request.app.state.settings.run_jobs_inline:
            run.state = "running"
            result = sync_products(session, request.app.state.coinbase_client)
            run.state = "succeeded"
            run.finished_at = datetime.now(UTC)
            run.details = result
        else:
            dispatch_sync_job(request.app, run.id)
        return {"sync_run_id": run.id, "queued": True}

    @app.post(f"{app.state.settings.api_prefix}/markets/configure", response_model=MarketConfigResponse, dependencies=[ApiKeyDependency])
    def api_configure_market(payload: MarketConfigureRequest, request: Request, session: Session = DbSession):
        config = configure_market(session, request.app.state.settings, request.app.state.coinbase_client, payload)
        if config.market_id and config.state != "rejected":
            if request.app.state.settings.run_jobs_inline:
                try:
                    with session.begin_nested():
                        activate_market(session, request.app.state.settings, request.app.state.coinbase_client, config.market_id)
                except Exception as exc:
                    config.state = "pending"
                    config.reason_code = "activation_failed"
                    config.reason_detail = str(exc)
            else:
                dispatch_activation_job(request.app, config.market_id)
            session.flush()
            session.refresh(config)
        return config

    @app.patch(f"{app.state.settings.api_prefix}/markets/{{market_id}}", response_model=MarketResponse, dependencies=[ApiKeyDependency])
    def api_patch_market(market_id: str, payload: MarketPatchRequest, session: Session = DbSession):
        market = session.query(Market).filter(Market.id == market_id).one_or_none()
        if market is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="market_not_found")
        return patch_market(session, market, payload)

    @app.get(f"{app.state.settings.api_prefix}/markets/{{market_id}}/status", dependencies=[ApiKeyDependency])
    def api_market_status(market_id: str, request: Request, session: Session = DbSession) -> dict:
        market = session.query(Market).filter(Market.id == market_id).one_or_none()
        if market is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="market_not_found")
        payload = market_status_payload(session, request.app.state.settings, market)
        return {
            "market": MarketResponse.model_validate(payload["market"]).model_dump(),
            "fresh": payload["fresh"],
            "latest_tick": None if payload["latest_tick"] is None else {
                "price": payload["latest_tick"].last_price,
                "bid": payload["latest_tick"].bid_price,
                "ask": payload["latest_tick"].ask_price,
                "observed_at": payload["latest_tick"].observed_at,
            },
            "latest_feature": None if payload["latest_feature"] is None else {
                "ema_fast": payload["latest_feature"].ema_fast,
                "ema_slow": payload["latest_feature"].ema_slow,
                "rsi": payload["latest_feature"].rsi,
                "volume_signal": payload["latest_feature"].volume_signal,
                "regime": payload["latest_feature"].regime,
                "observed_at": payload["latest_feature"].observed_at,
            },
            "subscriptions": [{"timeframe": sub.timeframe, "sync_profile": sub.sync_profile, "is_active": sub.is_active} for sub in payload["subscriptions"]],
            "configs": [MarketConfigResponse.model_validate(config).model_dump() for config in payload["configs"]],
        }

    @app.get(f"{app.state.settings.api_prefix}/markets/{{market_id}}/ticker", dependencies=[ApiKeyDependency])
    def api_market_ticker(market_id: str, session: Session = DbSession) -> dict:
        tick = latest_market_tick(session, market_id)
        if tick is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="ticker_not_found")
        return {
            "market_id": market_id,
            "price": tick.last_price,
            "bid": tick.bid_price,
            "ask": tick.ask_price,
            "volume_24h": tick.volume_24h,
            "observed_at": tick.observed_at,
        }

    @app.get(f"{app.state.settings.api_prefix}/markets/{{market_id}}/candles", dependencies=[ApiKeyDependency])
    def api_market_candles(market_id: str, timeframe: str = "1m", session: Session = DbSession) -> list[dict]:
        candles = (
            session.query(MarketCandle)
            .filter_by(market_id=market_id, timeframe=timeframe)
            .order_by(MarketCandle.start_at.desc())
            .limit(200)
            .all()
        )
        return [
            {
                "timeframe": candle.timeframe,
                "start_at": candle.start_at,
                "open": candle.open,
                "high": candle.high,
                "low": candle.low,
                "close": candle.close,
                "volume": candle.volume,
            }
            for candle in candles
        ]

    @app.get(f"{app.state.settings.api_prefix}/markets/{{market_id}}/features", dependencies=[ApiKeyDependency])
    def api_market_features(market_id: str, timeframe: str = "1m", session: Session = DbSession) -> dict:
        snapshot = latest_feature_snapshot(session, market_id, timeframe)
        if snapshot is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="features_not_found")
        return {
            "market_id": market_id,
            "timeframe": timeframe,
            "ema_fast": snapshot.ema_fast,
            "ema_slow": snapshot.ema_slow,
            "rsi": snapshot.rsi,
            "volume_signal": snapshot.volume_signal,
            "regime": snapshot.regime,
            "observed_at": snapshot.observed_at,
            "payload": snapshot.payload,
        }

    @app.post(f"{app.state.settings.api_prefix}/wallets", response_model=WalletResponse, dependencies=[ApiKeyDependency])
    def api_create_wallet(payload: WalletCreateRequest, session: Session = DbSession):
        return create_wallet(session, payload.name, payload.owner_ref)

    @app.get(f"{app.state.settings.api_prefix}/wallets", response_model=list[WalletSummaryResponse], dependencies=[ApiKeyDependency])
    def api_list_wallets(session: Session = DbSession):
        return list_wallet_summaries(session)

    @app.get(f"{app.state.settings.api_prefix}/wallets/{{wallet_id}}", response_model=WalletSummaryResponse, dependencies=[ApiKeyDependency])
    def api_get_wallet(wallet_id: str, session: Session = DbSession):
        wallet = session.query(Wallet).filter(Wallet.id == wallet_id).one_or_none()
        if wallet is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="wallet_not_found")
        return {
            "id": wallet.id,
            "name": wallet.name,
            "owner_ref": wallet.owner_ref,
            "created_at": wallet.created_at,
            "balances": [BalanceResponse.model_validate(balance).model_dump() for balance in wallet_balances(session, wallet_id)],
        }

    @app.post(f"{app.state.settings.api_prefix}/wallets/{{wallet_id}}/deposits", dependencies=[ApiKeyDependency])
    def api_wallet_deposit(wallet_id: str, payload: DepositRequest, session: Session = DbSession):
        tx = deposit_to_wallet(session, wallet_id, payload)
        return {"transaction_id": tx.id, "reference": tx.reference}

    @app.get(f"{app.state.settings.api_prefix}/wallets/{{wallet_id}}/balances", response_model=list[BalanceResponse], dependencies=[ApiKeyDependency])
    def api_wallet_balances(wallet_id: str, session: Session = DbSession):
        wallet = session.query(Wallet).filter(Wallet.id == wallet_id).one_or_none()
        if wallet is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="wallet_not_found")
        return wallet_balances(session, wallet_id)

    @app.get(f"{app.state.settings.api_prefix}/wallets/{{wallet_id}}/positions", response_model=list[PositionResponse], dependencies=[ApiKeyDependency])
    def api_wallet_positions(wallet_id: str, open_only: bool = False, session: Session = DbSession):
        wallet = session.query(Wallet).filter(Wallet.id == wallet_id).one_or_none()
        if wallet is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="wallet_not_found")
        return wallet_positions(session, wallet_id, open_only=open_only)

    @app.post(f"{app.state.settings.api_prefix}/orders/preview", response_model=OrderResponse, dependencies=[ApiKeyDependency])
    def api_order_preview(payload: OrderPreviewRequest, request: Request, session: Session = DbSession):
        return preview_order(session, request.app.state.settings, payload)

    @app.post(f"{app.state.settings.api_prefix}/orders/market", response_model=OrderResponse, dependencies=[ApiKeyDependency])
    def api_execute_order(payload: OrderPreviewRequest, request: Request, session: Session = DbSession):
        return execute_order(session, request.app.state.settings, payload)

    @app.get(f"{app.state.settings.api_prefix}/orders", dependencies=[ApiKeyDependency])
    def api_list_orders(session: Session = DbSession):
        orders = session.query(Order).order_by(Order.created_at.desc()).limit(100).all()
        return [OrderResponse.model_validate(order).model_dump() for order in orders]

    @app.get(f"{app.state.settings.api_prefix}/fills", dependencies=[ApiKeyDependency])
    def api_list_fills(session: Session = DbSession):
        fills = session.query(Fill).order_by(Fill.created_at.desc()).limit(100).all()
        return [{"id": fill.id, "order_id": fill.order_id, "market_id": fill.market_id, "price": fill.price, "base_size": fill.base_size, "quote_size": fill.cuote_size, "fee_amount": fill.fee_amount, "fee_asset_symbol": fill.fee_asset_symbol, "slippage_bps": fill.slippage_bps, "created_at": fill.created_at} for fill in fills]

    @app.get(f"{app.state.settings.api_prefix}/pnl", dependencies=[ApiKeyDependency])
    def api_list_pnl(session: Session = DbSession):
        events = session.query(PnlEvent).order_by(PnlEvent.created_at.desc()).limit(100).all()
        return [{"id": event.id, "wallet_id": event.wallet_id, "market_id": event.market_id, "event_type": event.event_type, "amount_quote": event.amount_quote, "details": event.details, "created_at": event.created_at} for event in events]

    @app.post(f"{app.state.settings.api_prefix}/agent-runs", dependencies=[ApiKeyDependency])
    def api_agent_run(payload: AgentRunRequest, session: Session = DbSession):
        row = AgentRun(**payload.model_dump())
        session.add(row)
        session.flush()
        return {"id": row.id}

    @app.post(f"{app.state.settings.api_prefix}/agent-decisions", dependencies=[ApiKeyDependency])
    def api_agent_decision(payload: AgentDecisionRequest, session: Session = DbSession):
        row = AgentDecision(**payload.model_dump())
        session.add(row)
        session.flush()
        return {"id": row.id}

    @app.post(f"{app.state.settings.api_prefix}/risk-reviews", dependencies=[ApiKeyDependency])
    def api_risk_review(payload: RiskReviewRequest, session: Session = DbSession):
        row = RiskReview(**payload.model_dump())
        session.add(row)
        session.flush()
        return {"id": row.id}

    @app.post(f"{app.state.settings.api_prefix}/reviews/strategic", dependencies=[ApiKeyDependency])
    def api_strategic_review(payload: ReviewRequest, session: Session = DbSession):
        row = StrategicReview(summary=payload.summary, payload=payload.payload)
        session.add(row)
        session.flush()
        return {"id": row.id}

    @app.post(f"{app.state.settings.api_prefix}/reviews/postmortem", dependencies=[ApiKeyDependency])
    def api_postmortem_review(payload: ReviewRequest, session: Session = DbSession):
        row = PostmortemReport(summary=payload.summary, payload=payload.payload)
        session.add(row)
        session.flush()
        return {"id": row.id}

    @app.post(f"{app.state.settings.api_prefix}/alerts", dependencies=[ApiKeyDependency])
    def api_market_alert(payload: MarketAlertRequest, session: Session = DbSession):
        row = MarketAlert(**payload.model_dump())
        session.add(row)
        session.flush()
        return {"id": row.id}

    @app.get(f"{app.state.settings.api_prefix}/alerts/live", dependencies=[ApiKeyDependency])
    def api_live_alerts(session: Session = DbSession):
        rows = session.query(MarketAlert).order_by(MarketAlert.created_at.desc()).limit(50).all()
        return [
            {
                "id": row.id,
                "market_id": row.market_id,
                "wallet_id": row.wallet_id,
                "side": row.side,
                "conviction": row.conviction,
                "title": row.title,
                "message": row.message,
                "expires_at": row.expires_at,
                "payload": row.payload,
                "created_at": row.created_at,
            }
            for row in rows
        ]

    @app.get(f"{app.state.settings.api_prefix}/reports/strategic", dependencies=[ApiKeyDependency])
    def api_list_strategic_reports(session: Session = DbSession):
        return [{"id": row.id, "summary": row.summary, "payload": row.payload, "created_at": row.created_at} for row in session.query(StrategicReview).order_by(StrategicReview.created_at.desc()).limit(50).all()]

    @app.get(f"{app.state.settings.api_prefix}/reports/postmortems", dependencies=[ApiKeyDependency])
    def api_list_postmortems(session: Session = DbSession):
        return [{"id": row.id, "summary": row.summary, "payload": row.payload, "created_at": row.created_at} for row in session.query(PostmortemReport).order_by(PostmortemReport.created_at.desc()).limit(50).all()]

app = create_app()
