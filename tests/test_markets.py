def test_configure_valid_pair_activates_market(client, headers):
    response = client.post(
        "/v1/markets/configure",
        headers=headers,
        json={
            "base_asset": "BTC",
            "quote_asset": "USD",
            "desired_timeframes": ["1m", "5m"],
            "requested_by": "tester",
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["state"] == "enabled"
    assert payload["market_id"] is not None

    status_response = client.get(f"/v1/markets/{payload['market_id']}/status", headers=headers)
    assert status_response.status_code == 200
    status_payload = status_response.json()
    assert status_payload["market"]["status"] == "enabled"
    assert status_payload["fresh"] is True
    assert status_payload["latest_feature"]["regime"] in {"bullish", "neutral", "bearish"}


def test_invalid_pair_is_rejected(client, headers):
    response = client.post(
        "/v1/markets/configure",
        headers=headers,
        json={"base_asset": "NOPE", "quote_asset": "USD", "requested_by": "tester"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["state"] == "rejected"
    assert payload["reason_code"] == "unsupported_pair"


def test_repeated_market_configuration_is_idempotent(client, headers):
    first = client.post(
        "/v1/markets/configure",
        headers=headers,
        json={"base_asset": "ETH", "quote_asset": "DAI", "requested_by": "tester"},
    )
    second = client.post(
        "/v1/markets/configure",
        headers=headers,
        json={"base_asset": "ETH", "quote_asset": "DAI", "requested_by": "tester"},
    )
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]


def test_markets_endpoint_supports_symbol_filters(client, headers):
    client.post(
        "/v1/markets/configure",
        headers=headers,
        json={"base_asset": "BTC", "quote_asset": "USD", "requested_by": "tester"},
    )
    client.post(
        "/v1/markets/configure",
        headers=headers,
        json={"base_asset": "ETH", "quote_asset": "USD", "requested_by": "tester"},
    )

    response = client.get("/v1/markets?base_asset=BTC&quote_asset=USD", headers=headers)
    assert response.status_code == 200
    payload = response.json()
    assert len(payload) == 1
    assert payload[0]["base_asset_symbol"] == "BTC"
    assert payload[0]["quote_asset_symbol"] == "USD"


def test_market_configuration_accepts_agent_friendly_aliases(client, headers):
    response = client.post(
        "/v1/markets/configure",
        headers=headers,
        json={
            "base_asset": "BTC",
            "quote_asset": "USD",
            "timeframes": ["1m", "5m"],
            "paper_trading_enabled": True,
            "requested_by": "tester",
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["desired_timeframes"] == ["1m", "5m"]
    assert payload["paper_trading_enabled"] is True


def test_configure_returns_pending_when_inline_activation_fails(settings, headers):
    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.services.coinbase import MockCoinbaseClient

    class FailingTickerClient(MockCoinbaseClient):
        def get_ticker(self, product_id: str):
            raise RuntimeError("ticker backend unavailable")

    app = create_app(settings=settings, coinbase_client=FailingTickerClient())

    with TestClient(app) as client:
        response = client.post(
            "/v1/markets/configure",
            headers=headers,
            json={
                "base_asset": "BTC",
                "quote_asset": "USD",
                "requested_by": "tester",
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["market_id"] is not None
    assert payload["state"] == "pending"
    assert payload["reason_code"] == "activation_failed"
    assert "ticker backend unavailable" in payload["reason_detail"]


def test_paused_market_cannot_trade(client, headers):
    config = client.post(
        "/v1/markets/configure",
        headers=headers,
        json={"base_asset": "DOGE", "quote_asset": "USD", "requested_by": "tester"},
    ).json()
    market_id = config["market_id"]
    pause_response = client.patch(f"/v1/markets/{market_id}", headers=headers, json={"status": "paused"})
    assert pause_response.status_code == 200
    preview = client.post(
        "/v1/orders/preview",
        headers=headers,
        json={
            "wallet_id": "missing",
            "market_id": market_id,
            "side": "buy",
            "quote_size": "10",
        },
    )
    assert preview.status_code in {404, 409}
