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
