# Crysim Agent Skill Handoff

## What This Service Is

Crysim is a backend for agent-driven paper crypto trading.

It does **not** run, schedule, or host agents.

It provides:

- Coinbase spot market discovery and market-data sync
- On-demand market pair activation
- Paper wallet, ledger, order simulation, fills, and PnL
- Storage for agent runs, decisions, risk reviews, strategic reviews, postmortems, and alerts
- A lightweight ops UI for operators

The intended pattern is:

1. External agent reads market data from Crysim
2. External agent decides what to do
3. External agent records its reasoning back into Crysim
4. External agent asks Crysim to simulate paper orders
5. Human may later review paper-trade behavior and choose whether to place real trades outside the system

## Deployment Model

This service is designed to run as a Docker stack in Portainer.

Main containers:

- `api`: FastAPI HTTP API and ops UI
- `worker`: market sync, backfill, and feature computation
- `postgres`: system of record
- `redis`: queues and lightweight state
- `prometheus`: metrics scraping
- `grafana`: dashboards

## Auth

All protected API requests require:

- Header: `X-Agent-API-Key: <APP_API_KEY>`

Do not hardcode secrets into a skill. Read the key from environment or a secret store.

## Current Known Base URLs

Use whichever deployment the operator provides.

- Portainer deployment in current environment: `http://10.0.0.75:1500`
- Local direct app default is typically: `http://localhost:8000`

## Design Constraints an Agent Should Respect

- Paper trading only. No real exchange order placement.
- Market pairs are data-driven. Do not assume only BTC, ETH, DOGE, or DAI exist.
- Always treat market activation as asynchronous. A pair may exist but not yet be tradable.
- Always check market status before using a pair for order simulation.
- Deposit funds into the paper wallet before placing orders.
- Use preview endpoints before sending paper orders when strategy logic needs estimated fees and slippage.
- Record decisions and reviews separately from orders. The audit trail matters.

## Core Workflow

### 1. Sync the market catalog

Use this when bootstrapping or refreshing available Coinbase spot products.

- `POST /v1/markets/sync`

### 2. Configure or enable a market pair

Use this to request that a pair be activated for data sync and paper trading.

- `POST /v1/markets/configure`

Example request:

```json
{
  "base_asset": "BTC",
  "quote_asset": "USD",
  "source_exchange": "coinbase",
  "timeframes": ["1m", "5m"],
  "paper_trading_enabled": true,
  "request_key": "agent-bootstrap-btcusd"
}
```

Compatibility note:

- `timeframes` and `desired_timeframes` are both accepted
- `paper_trading_enabled` and `enable_paper_trading` are both accepted

Expected behavior:

- If the pair exists on Coinbase and activation succeeds, the market moves to `enabled`
- If metadata must be refreshed first, the request may be `pending`
- If the pair is invalid or unsupported, it becomes `rejected`

### 3. Check market readiness

Before querying features or placing paper orders:

- `GET /v1/markets/{market_id}/status`

Important fields to inspect:

- `status`
- `tradable`
- `paper_trading_enabled`
- `fresh`
- `latest_tick`
- `latest_feature`

Only treat the market as ready when:

- `status = "enabled"`
- `tradable = true`
- `fresh = true`

Freshness note:

- `POST /v1/markets/sync` refreshes the Coinbase product catalog only
- it does **not** refresh ticker freshness for an already enabled market
- if a market becomes stale, call `POST /v1/markets/configure` again for that pair and poll status until `fresh = true`

### 4. Read market data

Use the configured market ID, not raw symbol strings, once the pair is active.

- `GET /v1/markets/{market_id}/ticker`
- `GET /v1/markets/{market_id}/candles?timeframe=1m`
- `GET /v1/markets/{market_id}/features?timeframe=1m`

### 5. Create a wallet and deposit paper funds

- `POST /v1/wallets`
- `GET /v1/wallets`
- `GET /v1/wallets/{wallet_id}`
- `POST /v1/wallets/{wallet_id}/deposits`
- `GET /v1/wallets/{wallet_id}/balances`
- `GET /v1/wallets/{wallet_id}/positions`

Wallet discovery note:

- agents should not assume they already know a wallet ID
- use `GET /v1/wallets` to discover available wallets and current balances
- use `GET /v1/wallets/{wallet_id}/positions?open_only=true` to discover sellable positions
- if a position has `quantity > 0`, that wallet can sell that market using `side = "sell"` and `base_size`

### 6. Preview and place simulated orders

- `POST /v1/orders/preview`
- `POST /v1/orders/market`
- `GET /v1/orders`
- `GET /v1/fills`
- `GET /v1/pnl`

Compatibility note:

- `quote_size` and `quote_amount` are both accepted
- `base_size` and `base_amount` are both accepted

### 7. Persist agent reasoning and outcomes

Use these to store the external agent's work product.

- `POST /v1/agent-runs`
- `POST /v1/agent-decisions`
- `POST /v1/risk-reviews`
- `POST /v1/reviews/strategic`
- `POST /v1/reviews/postmortem`
- `POST /v1/alerts`
- `GET /v1/alerts/live`
- `GET /v1/reports/strategic`
- `GET /v1/reports/postmortems`

## Endpoint Reference

### Health and Ops

- `GET /health/live`
- `GET /health/ready`
- `GET /metrics`
- `GET /ops/login`
- `POST /ops/login`
- `GET /ops`

### Market Management

- `GET /v1/markets`
- `GET /v1/markets/discovered`
- `POST /v1/markets/sync`
- `POST /v1/markets/configure`
- `PATCH /v1/markets/{market_id}`
- `GET /v1/markets/{market_id}/status`

`PATCH /v1/markets/{market_id}` is used for state/config changes such as pause or archive.

`GET /v1/markets` supports optional filters:

- `base_asset=BTC`
- `quote_asset=USD`
- `source_exchange=coinbase`
- `status=enabled`

### Market Data

- `GET /v1/markets/{market_id}/ticker`
- `GET /v1/markets/{market_id}/candles`
- `GET /v1/markets/{market_id}/features`

Useful query params:

- `timeframe=1m`
- `timeframe=5m`

### Wallets and Simulation

- `GET /v1/wallets`
- `GET /v1/wallets/{wallet_id}`
- `POST /v1/wallets`
- `POST /v1/wallets/{wallet_id}/deposits`
- `GET /v1/wallets/{wallet_id}/balances`
- `GET /v1/wallets/{wallet_id}/positions`
- `POST /v1/orders/preview`
- `POST /v1/orders/market`
- `GET /v1/orders`
- `GET /v1/fills`
- `GET /v1/pnl`

### Agent Storage

- `POST /v1/agent-runs`
- `POST /v1/agent-decisions`
- `POST /v1/risk-reviews`
- `POST /v1/reviews/strategic`
- `POST /v1/reviews/postmortem`
- `POST /v1/alerts`
- `GET /v1/alerts/live`
- `GET /v1/reports/strategic`
- `GET /v1/reports/postmortems`

## Example Requests

### Health Check

```bash
curl -H "X-Agent-API-Key: <APP_API_KEY>" \
  http://10.0.0.75:1500/health/live
```

### Sync Coinbase Products

```bash
curl -X POST \
  -H "X-Agent-API-Key: <APP_API_KEY>" \
  http://10.0.0.75:1500/v1/markets/sync
```

### Configure BTC/USD

```bash
curl -X POST \
  -H "Content-Type: application/json" \
  -H "X-Agent-API-Key: <APP_API_KEY>" \
  -d '{
    "base_asset": "BTC",
    "quote_asset": "USD",
    "source_exchange": "coinbase",
    "timeframes": ["1m", "5m"],
    "paper_trading_enabled": true,
    "request_key": "agent-bootstrap-btcusd"
  }' \
  http://10.0.0.75:1500/v1/markets/configure
```

### Create a Wallet

```bash
curl -X POST \
  -H "Content-Type: application/json" \
  -H "X-Agent-API-Key: <APP_API_KEY>" \
  -d '{
    "name": "paper-main",
    "owner_ref": "agent-paper-wallet"
  }' \
  http://10.0.0.75:1500/v1/wallets
```

### Discover Wallets

```bash
curl -H "X-Agent-API-Key: <APP_API_KEY>" \
  http://10.0.0.75:1500/v1/wallets
```

### Inspect Wallet and Open Positions

```bash
curl -H "X-Agent-API-Key: <APP_API_KEY>" \
  http://10.0.0.75:1500/v1/wallets/<wallet_id>
```

```bash
curl -H "X-Agent-API-Key: <APP_API_KEY>" \
  "http://10.0.0.75:1500/v1/wallets/<wallet_id>/positions?open_only=true"
```

### Deposit Paper USD

```bash
curl -X POST \
  -H "Content-Type: application/json" \
  -H "X-Agent-API-Key: <APP_API_KEY>" \
  -d '{
    "asset_symbol": "USD",
    "amount": "10000",
    "reference": "initial-capital"
  }' \
  http://10.0.0.75:1500/v1/wallets/<wallet_id>/deposits
```

### Preview a Market Buy

```bash
curl -X POST \
  -H "Content-Type: application/json" \
  -H "X-Agent-API-Key: <APP_API_KEY>" \
  -d '{
    "wallet_id": "<wallet_id>",
    "market_id": "<market_id>",
    "side": "buy",
    "quote_size": "250"
  }' \
  http://10.0.0.75:1500/v1/orders/preview
```

### Execute a Paper Market Buy

```bash
curl -X POST \
  -H "Content-Type: application/json" \
  -H "X-Agent-API-Key: <APP_API_KEY>" \
  -d '{
    "wallet_id": "<wallet_id>",
    "market_id": "<market_id>",
    "side": "buy",
    "quote_size": "250",
    "idempotency_key": "paper-buy-001"
  }' \
  http://10.0.0.75:1500/v1/orders/market
```

### Execute a Paper Market Sell

Use `base_size` for sells after discovering the position quantity from `GET /v1/wallets/{wallet_id}/positions?open_only=true`.

```bash
curl -X POST \
  -H "Content-Type: application/json" \
  -H "X-Agent-API-Key: <APP_API_KEY>" \
  -d '{
    "wallet_id": "<wallet_id>",
    "market_id": "<market_id>",
    "side": "sell",
    "base_size": "0.001",
    "idempotency_key": "paper-sell-001"
  }' \
  http://10.0.0.75:1500/v1/orders/market
```

### Record an Agent Run

```bash
curl -X POST \
  -H "Content-Type: application/json" \
  -H "X-Agent-API-Key: <APP_API_KEY>" \
  -d '{
    "agent_name": "local-signal-agent",
    "cadence": "1m",
    "model_name": "local-signal-model",
    "payload": {
      "market_id": "<market_id>",
      "summary": "EMA and RSI aligned bullish"
    }
  }' \
  http://10.0.0.75:1500/v1/agent-runs
```

### Record an Agent Decision

```bash
curl -X POST \
  -H "Content-Type: application/json" \
  -H "X-Agent-API-Key: <APP_API_KEY>" \
  -d '{
    "agent_run_id": "<agent_run_id>",
    "market_id": "<market_id>",
    "action": "buy_candidate",
    "confidence": 0.78,
    "reason_codes": ["ema_cross_up", "rsi_supportive"],
    "payload": {
      "ema_fast": 72710.0,
      "ema_slow": 72680.0,
      "rsi": 58.4,
      "volume_signal": "elevated"
    }
  }' \
  http://10.0.0.75:1500/v1/agent-decisions
```

### Record a Risk Review

```bash
curl -X POST \
  -H "Content-Type: application/json" \
  -H "X-Agent-API-Key: <APP_API_KEY>" \
  -d '{
    "agent_run_id": "<agent_run_id>",
    "market_id": "<market_id>",
    "verdict": "approved",
    "approved_size": "250",
    "reason_codes": ["wallet_limits_ok"],
    "payload": {
      "notes": "Position size within wallet limits"
    }
  }' \
  http://10.0.0.75:1500/v1/risk-reviews
```

### Create an Alert

```bash
curl -X POST \
  -H "Content-Type: application/json" \
  -H "X-Agent-API-Key: <APP_API_KEY>" \
  -d '{
    "market_id": "<market_id>",
    "side": "buy",
    "conviction": 0.78,
    "title": "Paper buy candidate approved",
    "message": "Paper long opened after local signal and risk approval"
  }' \
  http://10.0.0.75:1500/v1/alerts
```

## Example End-to-End Flow

This mirrors the intended system behavior:

1. `POST /v1/markets/sync`
2. `POST /v1/markets/configure` for `BTC/USD`
3. `GET /v1/markets/{market_id}/status`
4. `GET /v1/markets/{market_id}/features?timeframe=1m`
5. External agent computes signal
6. `POST /v1/agent-runs`
7. `POST /v1/agent-decisions`
8. `POST /v1/risk-reviews`
9. `POST /v1/wallets`
10. `POST /v1/wallets/{wallet_id}/deposits`
11. `POST /v1/orders/preview`
12. `POST /v1/orders/market`
13. Later, external agent checks exit conditions
14. `POST /v1/orders/market` for the simulated sell
15. `GET /v1/pnl`
16. `POST /v1/reviews/postmortem`

## Market State Semantics

Important market lifecycle values:

- `discovered`: product exists in metadata but is not enabled for trading
- `enabled`: active and available to agents
- `paused`: temporarily not tradable
- `rejected`: invalid or unsupported request
- `archived`: retained historically but inactive

For a skill, assume:

- `enabled` does not always mean immediately safe to trade
- `tradable=true` and `fresh=true` are the stronger readiness checks

## Current Known Working Pair

In the current live deployment, `BTC-USD` has been successfully enabled and was observed as tradable.

Do not hardcode the current market UUID into a skill unless the operator explicitly wants an environment-specific shortcut.

Prefer:

1. configure the pair
2. read back the returned `market_id`
3. use that `market_id` for all later calls

## Coinbase Integration Notes

- v1 uses direct HTTP calls to Coinbase public market-data endpoints
- v1 does not require a Coinbase bearer token for public spot market data reads
- Exchange trading is simulated internally; Crysim does not place real Coinbase orders

## Common Failure Cases

### `401` or invalid API key

Likely causes:

- Portainer stack env vars do not match the operator's expected key
- API container was not redeployed after env changes
- Header name is wrong or missing

Expected header:

- `X-Agent-API-Key`

### Market exists but no candles or features appear

Likely causes:

- pair activation has not completed yet
- worker is not running
- market is enabled but not yet fresh

Check:

- `GET /v1/markets/{market_id}/status`

### Pair activation request succeeds but trading still fails

Check:

- `status`
- `tradable`
- `fresh`
- wallet balances
- whether the pair is `paused` or `archived`

If the failure is `stale_market_data`:

- do not wait on `sync_run_id`
- do not assume `/v1/markets/sync` will fix it
- re-run `POST /v1/markets/configure` for that pair
- poll `GET /v1/markets/{market_id}/status` until `fresh = true`

### Agent cannot tell what it can sell

Do not use `{wallet_id}` as a literal placeholder.

Use:

1. `GET /v1/wallets`
2. `GET /v1/wallets/{wallet_id}`
3. `GET /v1/wallets/{wallet_id}/positions?open_only=true`

Then:

- choose a position with `quantity > 0`
- submit a sell with `side = "sell"` and `base_size`

### No market data at startup

The worker should not assume every discovered pair is active.

Expected startup pattern:

1. API and worker initialize schema
2. seed assets and baseline config
3. market sync may populate discovered Coinbase products
4. a market must still be configured or enabled before it becomes a tradable paper market

## What a Future Skill Should Teach Another Agent

If you turn this into a Codex skill, the skill should emphasize:

- how to authenticate
- how to sync and configure pairs
- how to verify market readiness
- how to create wallets and fund them
- how to preview and place paper trades
- how to record decisions, reviews, and alerts
- that Crysim is backend infrastructure only, not an agent runtime

It should also include guardrails:

- never assume a market is ready without checking status
- never treat `/v1/markets/sync` as a market-freshness refresh
- never place a paper order before wallet funding
- never assume a wallet ID; discover wallets first
- never attempt a sell without reading current positions
- never confuse paper fills with real exchange execution
- always preserve the audit trail by logging decisions and risk reviews

## Suggested Skill Layout

Recommended minimal structure:

```text
skill/
  SKILL.md
  references/
    crysim-agent-handoff.md
```

Recommended split:

- `SKILL.md`: short procedural guidance
- `references/crysim-agent-handoff.md`: fuller endpoint catalog and examples

## Short Skill Summary

If you need a condensed summary for the top of a skill:

> Crysim is an agent-facing paper-trading backend. Authenticate with `X-Agent-API-Key`, sync and configure a market pair, wait until the market is enabled, tradable, and fresh, then read ticker or feature data, create and fund a paper wallet, preview and submit paper orders, and store agent runs, decisions, reviews, and alerts for auditability.
