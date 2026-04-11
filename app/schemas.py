from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from app.enums import MarketStatus, OrderSide


class ModelBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class MarketConfigureRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    base_asset: str
    quote_asset: str
    source_exchange: str = "coinbase"
    preferred_product_id: str | None = None
    desired_timeframes: list[str] = Field(
        default_factory=lambda: ["1m", "5m", "1h"],
        validation_alias=AliasChoices("desired_timeframes", "timeframes"),
    )
    sync_profile: str = "standard"
    enable_paper_trading: bool = Field(
        default=True,
        validation_alias=AliasChoices("enable_paper_trading", "paper_trading_enabled"),
    )
    requested_by: str = "agent"
    request_key: str | None = None


class MarketPatchRequest(BaseModel):
    status: MarketStatus | None = None
    paper_trading_enabled: bool | None = None
    sync_profile: str | None = None


class MarketResponse(ModelBase):
    id: str
    external_product_id: str
    base_asset_symbol: str
    quote_asset_symbol: str
    source_exchange: str
    status: str
    tradable: bool
    paper_trading_enabled: bool
    last_synced_at: datetime | None


class MarketConfigResponse(ModelBase):
    id: str
    market_id: str | None
    request_key: str
    base_asset_symbol: str
    quote_asset_symbol: str
    source_exchange: str
    preferred_product_id: str | None
    desired_timeframes: list[str]
    sync_profile: str
    paper_trading_enabled: bool
    state: str
    reason_code: str | None
    reason_detail: str | None
    created_at: datetime
    updated_at: datetime


class WalletCreateRequest(BaseModel):
    name: str
    owner_ref: str | None = None


class WalletResponse(ModelBase):
    id: str
    name: str
    owner_ref: str | None
    created_at: datetime


class DepositRequest(BaseModel):
    asset_symbol: str
    amount: Decimal
    reference: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class BalanceResponse(BaseModel):
    asset_symbol: str
    amount: Decimal


class WalletSummaryResponse(WalletResponse):
    balances: list[BalanceResponse]


class PositionResponse(ModelBase):
    id: str
    wallet_id: str
    market_id: str
    base_asset_symbol: str
    quote_asset_symbol: str
    quantity: Decimal
    avg_entry_price: Decimal
    cost_basis_quote: Decimal
    realized_pnl_quote: Decimal
    updated_at: datetime


class OrderPreviewRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    wallet_id: str
    market_id: str
    side: OrderSide
    quote_size: Decimal | None = Field(default=None, validation_alias=AliasChoices("quote_size", "quote_amount"))
    base_size: Decimal | None = Field(default=None, validation_alias=AliasChoices("base_size", "base_amount"))
    requested_by: str | None = None
    idempotency_key: str | None = None


class OrderResponse(ModelBase):
    id: str
    wallet_id: str
    market_id: str
    side: str
    order_type: str
    status: str
    base_size: Decimal
    quote_size: Decimal
    price: Decimal
    fee_amount: Decimal
    fee_asset_symbol: str
    slippage_bps: int
    requested_by: str | None
    rejection_reason: str | None
    created_at: datetime


class FillResponse(ModelBase):
    id: str
    order_id: str
    market_id: str
    price: Decimal
    base_size: Decimal
    quote_size: Decimal
    fee_amount: Decimal
    fee_asset_symbol: str
    slippage_bps: int
    created_at: datetime


class AgentRunRequest(BaseModel):
    agent_name: str
    cadence: str | None = None
    model_name: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class AgentDecisionRequest(BaseModel):
    agent_run_id: str | None = None
    market_id: str | None = None
    wallet_id: str | None = None
    action: str
    confidence: Decimal | None = None
    reason_codes: list[str] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)


class RiskReviewRequest(BaseModel):
    agent_run_id: str | None = None
    market_id: str | None = None
    wallet_id: str | None = None
    verdict: str
    approved_size: Decimal | None = None
    reason_codes: list[str] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)


class ReviewRequest(BaseModel):
    summary: str
    payload: dict[str, Any] = Field(default_factory=dict)


class MarketAlertRequest(BaseModel):
    market_id: str | None = None
    wallet_id: str | None = None
    side: str
    conviction: Decimal | None = None
    title: str
    message: str
    expires_at: datetime | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
