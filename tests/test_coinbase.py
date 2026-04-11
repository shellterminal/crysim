from decimal import Decimal

from app.services.coinbase import CoinbasePublicClient


def test_extract_trade_price_prefers_latest_trade():
    payload = {
        "trades": [
            {"price": "64250.12"},
        ],
        "best_bid": "64249.00",
        "best_ask": "64251.00",
    }
    assert CoinbasePublicClient._extract_trade_price(payload) == Decimal("64250.12")


def test_extract_trade_price_falls_back_to_top_level_price():
    payload = {"price": "123.45"}
    assert CoinbasePublicClient._extract_trade_price(payload) == Decimal("123.45")


def test_extract_trade_price_returns_none_when_missing():
    payload = {"best_bid": "99", "best_ask": "101"}
    assert CoinbasePublicClient._extract_trade_price(payload) is None
