# Crysim

Crysim is a Docker-first backend for agent-driven crypto paper trading. It provides:

- Coinbase market discovery and market-data ingestion
- on-demand market pair activation
- paper wallets, ledger accounting, positions, simulated fills, and PnL
- storage endpoints for external agent decisions, reviews, and alerts
- a small internal ops UI
- Prometheus and Grafana integration for Portainer stack deployments
- built with GPT-5.4 and Codex

## Quick start

1. Copy `.env.example` to `.env`.
2. Set `APP_API_KEY`. Coinbase credentials are optional for v1 because the current market-data integration uses public endpoints.
3. Start the stack:

```powershell
docker compose up --build
```

4. Open:
   - API docs: `http://localhost:8000/docs`
   - Ops UI: `http://localhost:8000/ops/login`
   - Grafana: `http://localhost:3000`
   - Prometheus: `http://localhost:9090`

## Notes

- External agents call this backend; it does not run or schedule them.
- The worker container handles market sync, market activation, and feature calculation.
- For tests and local development, jobs can run inline by setting `RUN_JOBS_INLINE=true`.
- Agent handoff and skill-import guidance lives in `docs/agent-skill-handoff.md`.
