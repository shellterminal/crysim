#!/usr/bin/env python3
"""
Crysim hourly status reporter.

Direct execution only:
    python3 /path/to/crysum-hourly-report.py

This script:
- authenticates with APP_API_KEY
- reads all wallets from Crysim
- aggregates USD and BTC balances across wallets
- fetches BTC/USD ticker for estimated wallet value
- prints a Discord-friendly status message
- relies on stdout delivery via the scheduler/runtime
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import requests


APP_API_KEY = os.environ.get("APP_API_KEY", "change-me")
CRYSIM_API_URL = os.environ.get("CRYSIM_API_URL", "http://10.0.0.75:1500").rstrip("/")
LOG_PATH = Path(os.environ.get("CRYSIM_HOURLY_LOG_PATH", "/var/log/crysum/hourly-report.log"))
REQUEST_TIMEOUT = float(os.environ.get("CRYSIM_TIMEOUT_SECONDS", "15"))

API_PREFIX = f"{CRYSIM_API_URL}/v1"
HEADERS = {
    "X-Agent-API-Key": APP_API_KEY,
    "Content-Type": "application/json",
}

BASE_ASSET = "BTC"
QUOTE_ASSET = "USD"


def log(message: str) -> None:
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    line = f"[{timestamp}] {message}"
    print(line)
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass


def to_decimal(value: Any, default: Decimal = Decimal("0")) -> Decimal:
    if value is None:
        return default
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return default


def http_json(method: str, path: str, **kwargs: Any) -> Any:
    response = requests.request(
        method=method,
        url=f"{API_PREFIX}{path}",
        headers=kwargs.pop("headers", HEADERS),
        timeout=kwargs.pop("timeout", REQUEST_TIMEOUT),
        **kwargs,
    )
    response.raise_for_status()
    if response.content:
        return response.json()
    return None


def resolve_market_id() -> str:
    payload = http_json(
        "POST",
        "/markets/configure",
        json={
            "base_asset": BASE_ASSET,
            "quote_asset": QUOTE_ASSET,
            "requested_by": "crysum-hourly-report",
        },
    )
    market_id = payload.get("market_id")
    if not market_id:
        raise RuntimeError(f"Configure did not return market_id: {payload!r}")
    return market_id


def get_btc_price(market_id: str) -> Decimal:
    payload = http_json("GET", f"/markets/{market_id}/ticker")
    return to_decimal(payload.get("price"))


def list_wallets() -> list[dict[str, Any]]:
    payload = http_json("GET", "/wallets")
    if not isinstance(payload, list):
        raise RuntimeError(f"Unexpected wallet payload: {payload!r}")
    return payload


def wallet_balances(wallet: dict[str, Any]) -> dict[str, Decimal]:
    balances: dict[str, Decimal] = {}
    for row in wallet.get("balances") or []:
        symbol = str(row.get("asset_symbol", "")).upper()
        if not symbol:
            continue
        balances[symbol] = to_decimal(row.get("amount"))
    return balances


def get_recent_orders(limit: int = 100) -> list[dict[str, Any]]:
    payload = http_json("GET", "/orders")
    if not isinstance(payload, list):
        return []
    return payload[:limit]


def summarize_wallets(wallets: list[dict[str, Any]]) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "wallet_count": len(wallets),
        "funded_wallet_count": 0,
        "total_usd": Decimal("0"),
        "total_btc": Decimal("0"),
        "wallet_rows": [],
    }

    for wallet in wallets:
        balances = wallet_balances(wallet)
        usd = balances.get("USD", Decimal("0"))
        btc = balances.get("BTC", Decimal("0"))
        funded = usd > 0 or btc > 0
        if funded:
            summary["funded_wallet_count"] += 1
        summary["total_usd"] += usd
        summary["total_btc"] += btc
        summary["wallet_rows"].append(
            {
                "id": wallet.get("id"),
                "name": wallet.get("name"),
                "usd": usd,
                "btc": btc,
                "funded": funded,
            }
        )

    summary['wallet_rows'].sort(key=lambda row: (row['funded'], row['usd'], row['btc']), reverse=True)
    return summary


def format_message(
    *,
    wallet_summary: dict[str, Any],
    btc_price: Decimal | None,
    recent_orders: list[dict[str, Any]],
    market_warning: str | None = None,
) -> str:
    total_usd = wallet_summary["total_usd"]
    total_btc = wallet_summary["total_btc"]
    estimated_value = total_usd + (total_btc * btc_price) if btc_price is not None else total_usd

    filled_orders = [row for row in recent_orders if row.get("status") == "filled"]
    latest_orders = filled_orders[:5]

    lines = [
        "Hourly Crysim Status",
        f"Wallets: {wallet_summary['funded_wallet_count']} funded / {wallet_summary['wallet_count']} total",
        f"USD: ${total_usd.quantize(Decimal('0.01')):,}",
        f"BTC: {total_btc.quantize(Decimal('0.00000001'))} BTC",
    ]

    if btc_price is not None:
        lines.append(f"BTC price: ${btc_price.quantize(Decimal('0.01')):,}")
        lines.append(f"Estimated wallet value: ${estimated_value.quantize(Decimal('0.01')):,}")
    elif total_btc > 0:
        lines.append("BTC price: unavailable")
        lines.append(f"Estimated wallet value: >= ${estimated_value.quantize(Decimal('0.01')):,} (BTC mark unavailable)")
    else:
        lines.append("BTC price: unavailable")
        lines.append(f"Estimated wallet value: ${estimated_value.quantize(Decimal('0.01')):,}")

    if market_warning:
        lines.append(f"Market note: {market_warning}")

    lines.extend(["", "Funded wallets:"])

    funded_rows = [row for row in wallet_summary["wallet_rows"] if row["funded"]]
    if funded_rows:
        for row in funded_rows[:10]:
            lines.append(
                f"- {row['name']} ({row['id']}): USD ${row['usd'].quantize(Decimal('0.01')):,}, "
                f"BTC {row['btc'].quantize(Decimal('0.00000001'))}"
            )
    else:
        lines.append("- none")

    lines.extend(["", "Recent filled orders:"])
    if latest_orders:
        for order in latest_orders:
            lines.append(
                f"- {order.get('side')} {order.get('base_size')} BTC for ${order.get('quote_size')} "
                f"at ${order.get('price')} [{order.get('wallet_id')}]"
            )
    else:
        lines.append("- none")

    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines.extend(["", f"Generated: {timestamp}"])
    return "\n".join(lines)


def main() -> int:
    if not APP_API_KEY:
        log("APP_API_KEY is not set.")
        return 1

    log("=" * 72)
    log("CRYSUM HOURLY REPORT START")
    log("=" * 72)

    try:
        wallets = list_wallets()
        summary = summarize_wallets(wallets)
        orders = get_recent_orders()
        btc_price: Decimal | None = None
        market_warning: str | None = None
        try:
            market_id = resolve_market_id()
            btc_price = get_btc_price(market_id)
        except Exception as exc:
            market_warning = f"BTC market data unavailable ({exc})"
            log(f"CRYSUM HOURLY REPORT MARKET WARNING: {exc}")

        message = format_message(
            wallet_summary=summary,
            btc_price=btc_price,
            recent_orders=orders,
            market_warning=market_warning,
        )
        print(message)
        log("Hourly report emitted to stdout for scheduler delivery.")
        log("CRYSUM HOURLY REPORT COMPLETE")
        return 0
    except Exception as exc:
        log(f"CRYSUM HOURLY REPORT FAILED: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
