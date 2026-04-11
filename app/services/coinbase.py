from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Protocol

import httpx


@dataclass(slots=True)
class ProductRecord:
    product_id: str
    base_currency_id: str
    quote_currency_id: str
    product_type: str = "SPOT"
    is_disabled: bool = False
    cancel_only: bool = False
    limit_only: bool = False
    post_only: bool = False


@dataclass(slots=True)
class TickerRecord:
    product_id: str
    price: Decimal
    bid: Decimal
    ask: Decimal
    volume_24h: Decimal
    observed_at: datetime


@dataclass(slots=True)
class CandleRecord:
    start_at: datetime
    low: Decimal
    high: Decimal
    open: Decimal
    close: Decimal
    volume: Decimal


class CoinbaseClientProtocol(Protocol):
    def list_products(self) -> list[ProductRecord]: ...
    def get_ticker(self, product_id: str) -> TickerRecord: ...
    def get_candles(self, product_id: str, timeframe: str) -> list[CandleRecord]: ...


class CoinbasePublicClient:
    def __init__(self, base_url: str, bearer_token: str | None = None, timeout: float = 10.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.bearer_token = bearer_token
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.bearer_token:
            headers["Authorization"] = f"Bearer {self.bearer_token}"
        return headers

    def list_products(self) -> list[ProductRecord]:
        response = httpx.get(
            f"{self.base_url}/api/v3/brokerage/market/products",
            headers=self._headers(),
            timeout=self.timeout,
        )
        response.raise_for_status()
        payload = response.json()
        products = payload.get("products", payload)
        return [
            ProductRecord(
                product_id=item["product_id"],
                base_currency_id=item["base_currency_id"],
                quote_currency_id=item["quote_currency_id"],
                product_type=item.get("product_type", "SPOT"),
                is_disabled=item.get("is_disabled", False),
                cancel_only=item.get("cancel_only", False),
                limit_only=item.get("limit_only", False),
                post_only=item.get("post_only", False),
            )
            for item in products
        ]

    def get_ticker(self, product_id: str) -> TickerRecord:
        response = httpx.get(
            f"{self.base_url}/api/v3/brokerage/market/products/{product_id}/ticker",
            headers=self._headers(),
            timeout=self.timeout,
        )
        response.raise_for_status()
        payload = response.json()
        return TickerRecord(
            product_id=product_id,
            price=Decimal(str(payload["price"])),
            bid=Decimal(str(payload.get("best_bid", payload["price"]))),
            ask=Decimal(str(payload.get("best_ask", payload["price"]))),
            volume_24h=Decimal(str(payload.get("volume_24_h", "0"))),
            observed_at=datetime.now(UTC),
        )

    def get_candles(self, product_id: str, timeframe: str) -> list[CandleRecord]:
        granularity_map = {"1m": "ONE_MINUTE", "5m": "FIVE_MINUTE", "1h": "ONE_HOUR"}
        end = datetime.now(UTC)
        start = end - timedelta(hours=24)
        response = httpx.get(
            f"{self.base_url}/api/v3/brokerage/market/products/{product_id}/candles",
            headers=self._headers(),
            params={
                "start": int(start.timestamp()),
                "end": int(end.timestamp()),
                "granularity": granularity_map.get(timeframe, "ONE_MINUTE"),
            },
            timeout=self.timeout,
        )
        response.raise_for_status()
        payload = response.json()
        candles = payload.get("candles", payload)
        return [
            CandleRecord(
                start_at=datetime.fromtimestamp(int(item["start"]), tz=UTC),
                low=Decimal(str(item["low"])),
                high=Decimal(str(item["high"])),
                open=Decimal(str(item["open"])),
                close=Decimal(str(item["close"])),
                volume=Decimal(str(item.get("volume", "0"))),
            )
            for item in candles
        ]


class MockCoinbaseClient:
    def __init__(self) -> None:
        self._products = [
            ProductRecord("BTC-USD", "BTC", "USD"),
            ProductRecord("ETH-USD", "ETH", "USD"),
            ProductRecord("DOGE-USD", "DOGE", "USD"),
            ProductRecord("ETH-DAI", "ETH", "DAI"),
            ProductRecord("DOGE-DAI", "DOGE", "DAI"),
            ProductRecord("BTC-DAI", "BTC", "DAI"),
        ]

    def list_products(self) -> list[ProductRecord]:
        return self._products

    def get_ticker(self, product_id: str) -> TickerRecord:
        price_map = {
            "BTC-USD": Decimal("64000"),
            "ETH-USD": Decimal("3200"),
            "DOGE-USD": Decimal("0.22"),
            "ETH-DAI": Decimal("3215"),
            "DOGE-DAI": Decimal("0.23"),
            "BTC-DAI": Decimal("64100"),
        }
        price = price_map.get(product_id, Decimal("1"))
        return TickerRecord(
            product_id=product_id,
            price=price,
            bid=(price * Decimal("0.999")).quantize(Decimal("0.000000000001")),
            ask=(price * Decimal("1.001")).quantize(Decimal("0.000000000001")),
            volume_24h=Decimal("1000000"),
            observed_at=datetime.now(UTC),
        )

    def get_candles(self, product_id: str, timeframe: str) -> list[CandleRecord]:
        ticker = self.get_ticker(product_id)
        step = {"1m": 1, "5m": 5, "1h": 60}.get(timeframe, 1)
        candles: list[CandleRecord] = []
        for offset in range(30, 0, -1):
            close = ticker.price + Decimal(offset - 15) * Decimal("0.5")
            candles.append(
                CandleRecord(
                    start_at=datetime.now(UTC) - timedelta(minutes=offset * step),
                    low=(close * Decimal("0.99")).quantize(Decimal("0.000000000001")),
                    high=(close * Decimal("1.01")).quantize(Decimal("0.000000000001")),
                    open=(close * Decimal("0.995")).quantize(Decimal("0.000000000001")),
                    close=close.quantize(Decimal("0.000000000001")),
                    volume=Decimal("1000") + Decimal(offset * 15),
                )
            )
        return candles
