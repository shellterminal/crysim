def create_wallet_and_fund(client, headers):
    wallet = client.post("/v1/wallets", headers=headers, json={"name": "paper-main"}).json()
    deposit = client.post(
        f"/v1/wallets/{wallet['id']}/deposits",
        headers=headers,
        json={"asset_symbol": "USD", "amount": "10000", "reference": "seed-usd"},
    )
    assert deposit.status_code == 200
    return wallet


def test_newly_enabled_pair_can_be_traded(client, headers):
    wallet = create_wallet_and_fund(client, headers)
    config = client.post(
        "/v1/markets/configure",
        headers=headers,
        json={"base_asset": "BTC", "quote_asset": "USD", "requested_by": "tester"},
    ).json()
    order = client.post(
        "/v1/orders/market",
        headers=headers,
        json={
            "wallet_id": wallet["id"],
            "market_id": config["market_id"],
            "side": "buy",
            "quote_size": "1000",
            "idempotency_key": "buy-btc-1",
        },
    )
    assert order.status_code == 200
    payload = order.json()
    assert payload["status"] == "filled"
    assert payload["fee_amount"] != "0"

    balances = client.get(f"/v1/wallets/{wallet['id']}/balances", headers=headers).json()
    asset_symbols = {row["asset_symbol"] for row in balances}
    assert "BTC" in asset_symbols
    assert "USD" in asset_symbols


def test_order_preview_accepts_quote_amount_alias(client, headers):
    wallet = create_wallet_and_fund(client, headers)
    config = client.post(
        "/v1/markets/configure",
        headers=headers,
        json={"base_asset": "BTC", "quote_asset": "USD", "requested_by": "tester"},
    ).json()
    preview = client.post(
        "/v1/orders/preview",
        headers=headers,
        json={
            "wallet_id": wallet["id"],
            "market_id": config["market_id"],
            "side": "buy",
            "quote_amount": "250",
        },
    )
    assert preview.status_code == 200
    assert preview.json()["quote_size"] == "250"


def test_wallets_endpoint_lists_wallets_with_balances(client, headers):
    wallet = create_wallet_and_fund(client, headers)

    response = client.get("/v1/wallets", headers=headers)
    assert response.status_code == 200
    payload = response.json()
    assert len(payload) >= 1
    matching = next(row for row in payload if row["id"] == wallet["id"])
    assert matching["name"] == "paper-main"
    assert any(balance["asset_symbol"] == "USD" for balance in matching["balances"])


def test_wallet_detail_and_open_positions_support_sell_discovery(client, headers):
    wallet = create_wallet_and_fund(client, headers)
    config = client.post(
        "/v1/markets/configure",
        headers=headers,
        json={"base_asset": "BTC", "quote_asset": "USD", "requested_by": "tester"},
    ).json()
    buy = client.post(
        "/v1/orders/market",
        headers=headers,
        json={
            "wallet_id": wallet["id"],
            "market_id": config["market_id"],
            "side": "buy",
            "quote_size": "500",
            "idempotency_key": "wallet-position-btc-buy",
        },
    )
    assert buy.status_code == 200
    assert buy.json()["status"] == "filled"

    wallet_response = client.get(f"/v1/wallets/{wallet['id']}", headers=headers)
    assert wallet_response.status_code == 200
    wallet_payload = wallet_response.json()
    assert wallet_payload["id"] == wallet["id"]
    assert any(balance["asset_symbol"] == "BTC" for balance in wallet_payload["balances"])

    positions_response = client.get(f"/v1/wallets/{wallet['id']}/positions?open_only=true", headers=headers)
    assert positions_response.status_code == 200
    positions_payload = positions_response.json()
    assert len(positions_payload) == 1
    assert positions_payload[0]["market_id"] == config["market_id"]
    assert positions_payload[0]["base_asset_symbol"] == "BTC"


def test_archived_market_remains_queryable_but_not_tradable(client, headers):
    wallet = create_wallet_and_fund(client, headers)
    config = client.post(
        "/v1/markets/configure",
        headers=headers,
        json={"base_asset": "ETH", "quote_asset": "USD", "requested_by": "tester"},
    ).json()
    market_id = config["market_id"]
    patch = client.patch(f"/v1/markets/{market_id}", headers=headers, json={"status": "archived"})
    assert patch.status_code == 200

    ticker = client.get(f"/v1/markets/{market_id}/ticker", headers=headers)
    assert ticker.status_code == 200

    order = client.post(
        "/v1/orders/market",
        headers=headers,
        json={
            "wallet_id": wallet["id"],
            "market_id": market_id,
            "side": "buy",
            "quote_size": "100",
        },
    )
    assert order.status_code == 409


def test_agent_records_and_alerts_are_stored(client, headers):
    run = client.post("/v1/agent-runs", headers=headers, json={"agent_name": "local-signal"}).json()
    decision = client.post(
        "/v1/agent-decisions",
        headers=headers,
        json={"agent_run_id": run["id"], "action": "buy_candidate", "reason_codes": ["ema_cross_up"]},
    )
    review = client.post(
        "/v1/risk-reviews",
        headers=headers,
        json={"agent_run_id": run["id"], "verdict": "approve", "reason_codes": ["risk_ok"]},
    )
    alert = client.post(
        "/v1/alerts",
        headers=headers,
        json={"side": "buy", "title": "Swing alert", "message": "BTC momentum spike"},
    )
    assert decision.status_code == 200
    assert review.status_code == 200
    assert alert.status_code == 200

    live = client.get("/v1/alerts/live", headers=headers)
    assert live.status_code == 200
    assert live.json()[0]["title"] == "Swing alert"
