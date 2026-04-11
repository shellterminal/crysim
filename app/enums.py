from enum import StrEnum


class SourceExchange(StrEnum):
    COINBASE = "coinbase"


class MarketStatus(StrEnum):
    DISCOVERED = "discovered"
    PENDING = "pending"
    ENABLED = "enabled"
    PAUSED = "paused"
    REJECTED = "rejected"
    ARCHIVED = "archived"


class SyncJobType(StrEnum):
    PRODUCT_SYNC = "product_sync"
    MARKET_ACTIVATION = "market_activation"


class SyncState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class OrderSide(StrEnum):
    BUY = "buy"
    SELL = "sell"


class OrderStatus(StrEnum):
    PREVIEW = "preview"
    FILLED = "filled"
    REJECTED = "rejected"


class LedgerTransactionType(StrEnum):
    DEPOSIT = "deposit"
    TRADE = "trade"
    FEE = "fee"
    ADJUSTMENT = "adjustment"


class ReviewKind(StrEnum):
    STRATEGIC = "strategic"
    POSTMORTEM = "postmortem"
