#!/usr/bin/env python3
"""
Crysim daily summary reporter.

Direct execution only:
    python3 /path/to/crysum-daily-summary.py

This script:
- authenticates with APP_API_KEY
- reads all wallets from Crysim
- aggregates current balances across wallets
- resolves BTC/USD for current estimated wallet value
- summarizes today's orders and realized PnL from Crysim data
- prints a Discord-friendly daily summary
- relies on stdout delivery via the scheduler/runtime
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests


APP_API_KEY = os.environ.get("APP_API_KEY", "change-me")
CRYSIM_API_URL = os.environ.get("CRYSIM_API_URL", "http://10.0.0.75:1500").rstrip("/")
LOG_PATH = Path(os.environ.get("CRYSIM_DAILY_LOG_PATH", "/var/log/crysum/daily-summary.log"))
REQUEST_TIMEOUT = float(os.environ.get("CRYSIM_TIMEOUT_SECONDS", "15"))
REPORT_TZ = ZoneInfo(os.environ.get("CRYSIM_REPORT_TZ", "America/New_York"))
SUMMARY_OFFSET_DAYS = int(os.environ.get("CRYSIM_SUMMARY_OFFSET_DAYS", "1"))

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
            "requested_by": "crysum-daily-summary",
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


def summarize_wallets(wallets: list[dict[str, Any]]) -> dict[str, Any]:
    total_usd = Decimal("0")
    total_btc = Decimal("0")
    wallet_rows: list[dict[str, Any]] = []

    for wallet in wallets:
        balances = wallet_balances(wallet)
        usd = balances.get("USD", Decimal("0"))
        btc = balances.get("BTC", Decimal("0"))
        total_usd += usd
        total_btc += btc
        wallet_rows.append(
            {
                "id": wallet.get("id"),
                "name": wallet.get("name"),
                "usd": usd,
                "btc": btc,
            }
        )

    wallet_rows.sort(key=lambda row: (row["usd"], row["btc"]), reverse=True)
    return {
        "wallet_count": len(wallets),
        "total_usd": total_usd,
        "total_btc": total_btc,
        "wallet_rows": wallet_rows,
    }


def get_orders(limit: int = 100) -> list[dict[str, Any]]:
    payload = http_json("GET", "/orders")
    if isinstance(payload, list):
        return payload[:limit]
    return []


def get_pnl_events(limit: int = 100) -> list[dict[str, Any]]:
    payload = http_json("GET", "/pnl")
    if isinstance(payload, list):
        return payload[:limit]
    return []


def parse_timestamp(value: Any) -> datetime | None:
    if not value:
        return None
    text = str(value)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text).astimezone(timezone.utc)
    except ValueError:
        return None


def reporting_window() -> tuple[datetime, datetime, str]:
    now_local = datetime.now(REPORT_TZ)
    target_date = (now_local - timedelta(days=SUMMARY_OFFSET_DAYS)).date()
    start_local = datetime.combine(target_date, datetime.min.time(), tzinfo=REPORT_TZ)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc), target_date.isoformat()


def filter_items_for_window(items: list[dict[str, Any]], timestamp_key: str, start_utc: datetime, end_utc: datetime) -> list[dict[str, Any]]:
    filtered: list[dict[str, Any]] = []
    for item in items:
        ts = parse_timestamp(item.get(timestamp_key))
        if ts is None:
            continue
        if start_utc <= ts < end_utc:
            filtered.append(item)
    return filtered


def summarize_orders(orders: list[dict[str, Any]]) -> dict[str, Any]:
    filled = [row for row in orders if row.get("status") == "filled"]
    rejected = [row for row in orders if row.get("status") == "rejected"]
    buys = [row for row in filled if row.get("side") == "buy"]
    sells = [row for row in filled if row.get("side") == "sell"]
    return {
        "filled": filled,
        "count": len(filled),
        "buy_count": len(buys),
        "sell_count": len(sells),
        "rejected_count": len(rejected),
    }


def summarize_pnl(events: list[dict[str, Any]]) -> dict[str, Any]:
    realized = [row for row in events if row.get("event_type") == "realized"]
    total_realized = sum((to_decimal(row.get("amount_quote")) for row in realized), Decimal("0"))
    best = max(realized, key=lambda row: to_decimal(row.get("amount_quote")), default=None)
    worst = min(realized, key=lambda row: to_decimal(row.get("amount_quote")), default=None)
    return {
        "realized_events": realized,
        "total_realized": total_realized,
        "best": best,
        "worst": worst,
    }


def format_trade_event(event: dict[str, Any] | None) -> str:
    if not event:
        return "none"
    amount = to_decimal(event.get("amount_quote")).quantize(Decimal("0.01"))
    details = event.get("details") or {}
    order_id = details.get("order_id", "unknown-order")
    wallet_id = event.get("wallet_id", "unknown-wallet")
    sign = "+" if amount >= 0 else ""
    return f"{sign}${amount} on {order_id} [{wallet_id}]"


def current_posture(total_btc: Decimal, total_usd: Decimal, btc_price: Decimal | None, estimated_value: Decimal) -> str:
    if estimated_value <= 0:
        return "neutral"
    if btc_price is None:
        return "cash" if total_btc <= 0 else "unmarked"
    btc_value = total_btc * btc_price
    if total_btc <= 0:
        return "cash"
    btc_share = btc_value / estimated_value if estimated_value > 0 else Decimal("0")
    if btc_share >= Decimal("0.60"):
        return "bullish"
    if btc_share >= Decimal("0.20"):
        return "mixed"
    return "light-risk"


def format_message(
    *,
    report_date: str,
    wallet_summary: dict[str, Any],
    btc_price: Decimal | None,
    order_summary: dict[str, Any],
    pnl_summary: dict[str, Any],
    market_warning: str | None = None,
) -> str:
    total_usd = wallet_summary["total_usd"]
    total_btc = wallet_summary["total_btc"]
    estimated_value = total_usd + (total_btc * btc_price) if btc_price is not None else total_usd
    total_realized = pnl_summary["total_realized"]
    posture = current_posture(total_btc, total_usd, btc_price, estimated_value)

    lines = [
        "Daily Crysim Summary",
        f"Trading day: {report_date}",
        f"Wallets tracked: {wallet_summary['wallet_count']}",
        "",
        "Portfolio:",
        f"- Estimated wallet value: ${estimated_value.quantize(Decimal('0.01')):,}",
        f"- USD: ${total_usd.quantize(Decimal('0.01')):,}",
        f"- Posture: {posture}",
        "",
        "Trade activity:",
        f"- Filled orders: {order_summary['count']}",
        f"- Buys: {order_summary['buy_count']}",
        f"- Sells: {order_summary['sell_count']}",
        f"- Rejected orders: {order_summary['rejected_count']}",
        "",
        "PnL:",
        f"- Net realized PnL: ${total_realized.quantize(Decimal('0.01')):,}",
        f"- Best trade: {format_trade_event(pnl_summary['best'])}",
        f"- Worst trade: {format_trade_event(pnl_summary['worst'])}",
        "",
        "Funded wallets:",
    ]

    if btc_price is not None:
        lines.insert(7, f"- BTC: {total_btc.quantize(Decimal('0.00000001'))} BTC @ ${btc_price.quantize(Decimal('0.01')):,}")
    else:
        btc_line = f"- BTC: {total_btc.quantize(Decimal('0.00000001'))} BTC"
        if total_btc > 0:
            btc_line += " (mark unavailable)"
        lines.insert(7, btc_line)

    funded_rows = [row for row in wallet_summary["wallet_rows"] if row["usd"] > 0 or row["btc"] > 0]
    if funded_rows:
        for row in funded_rows[:10]:
            lines.append(
                f"- {row['name']} ({row['id']}): USD ${row['usd'].quantize(Decimal('0.01')):,}, "
                f"BTC {row['btc'].quantize(Decimal('0.00000001'))}"
            )
    else:
        lines.append("- none")

    lines.extend(
        [
            "",
            "Notes:",
            "- Start-of-day wallet value is not available because Crysim does not store daily balance snapshots yet.",
            "- Summary is based on live balances, today's orders, and today's realized PnL events.",
            "",
            f"Generated: {datetime.now(REPORT_TZ).strftime('%Y-%m-%d %I:%M %p %Z')}",
        ]
    )
    if market_warning:
        lines.insert(-2, f"- Market data note: {market_warning}")
    return "\n".join(lines)


def main() -> int:
    if not APP_API_KEY:
        log("APP_API_KEY is not set.")
        return 1

    log("=" * 72)
    log("CRYSUM DAILY SUMMARY START")
    log("=" * 72)

    try:
        wallets = list_wallets()
        wallet_summary = summarize_wallets(wallets)

        start_utc, end_utc, report_date = reporting_window()
        orders = filter_items_for_window(get_orders(), "created_at", start_utc, end_utc)
        pnl_events = filter_items_for_window(get_pnl_events(), "created_at", start_utc, end_utc)

        order_summary = summarize_orders(orders)
        pnl_summary = summarize_pnl(pnl_events)
        btc_price: Decimal | None = None
        market_warning: str | None = None
        try:
            market_id = resolve_market_id()
            btc_price = get_btc_price(market_id)
        except Exception as exc:
            market_warning = f"BTC market data unavailable ({exc})"
            log(f"CRYSUM DAILY SUMMARY MARKET WARNING: {exc}")
        message = format_message(
            report_date=report_date,
            wallet_summary=wallet_summary,
            btc_price=btc_price,
            order_summary=order_summary,
            pnl_summary=pnl_summary,
            market_warning=market_warning,
        )

        print(message)
        log("Daily summary emitted to stdout for scheduler delivery.")
        log("CRYSUM DAILY SUMMARY COMPLETE")
        return 0
    except Exception as exc:
        log(f"CRYSUM DAILY SUMMARY FAILED: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
