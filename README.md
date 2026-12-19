# AutoTrader AI

Private, personal-use autonomous trading research platform. M1 is the accepted paper-only foundation. M2 introduces an optional public market-data collector, not a working trading bot. The configured AUD 50 is not a funded balance. No order execution, learning or authenticated broker access exists. Never expose the development service to the internet.

## Quick start (Windows PowerShell; Python 3.12/3.13, Node 22.12+ (22 LTS), Git)

From repository root, backend terminal:

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements-dev.lock
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
```

If only Python 3.13 is installed, substitute `py -3.13`. Use a second terminal at root:

```powershell
cd frontend
npm ci
npm run dev
```

Open http://127.0.0.1:5173. API docs: http://127.0.0.1:8000/docs. SQLite is a local development fallback only.

## PostgreSQL via Docker Compose (alternative)

Copy `.env.example` to `.env`, replace the password with a random URL-safe password (letters/digits; never commit it), then `docker compose up --build -d`. Open the same local dashboard address. Stop with `docker compose down`; do not delete the database volume unless intended. Requires Docker already available at no additional cost. Ports are loopback-only; the database is not published.

## Market data (M2, optional)

The default is offline and paper-only. For read-only public market data, set the following before launching the backend in PowerShell:

```powershell
$env:AUTOTRADER_MARKET_DATA_ENABLED = "true"
```

For Compose, set `AUTOTRADER_MARKET_DATA_ENABLED=true` in the local `.env` file, then recreate the containers with `docker compose up --build -d`. No exchange API key, account, deposit or trading permission is needed. Availability of the public provider is network- and region-dependent; leave disabled if unavailable rather than bypassing restrictions. The dashboard shows BTCUSDT and ETHUSDT prices in USDT, live freshness status and completed one-minute candles. This is not a trading signal. The local API is `GET /api/market-data/status` and `GET /api/market-data/candles?symbol=BTCUSDT&limit=100`. Disable the feed by removing the flag or setting it false and restarting.

### Optional higher-resolution data

With the primary collector enabled, additionally set `$env:AUTOTRADER_MICRO_DATA_ENABLED = "true"` in the backend PowerShell session, or set `AUTOTRADER_MICRO_DATA_ENABLED=true` in the local Compose `.env` and recreate services. This enables aggregate trades and sampled best bid/ask only. No live execution or exchange account is involved. Use both switches false for fully offline operation. Read-only endpoints:

- `GET /api/market-data/micro/status`
- `GET /api/market-data/micro/trades?symbol=BTCUSDT&limit=100`
- `GET /api/market-data/micro/quotes?symbol=BTCUSDT&limit=100`

The new higher-resolution cache automatically removes aged/excess rows (default retention target 24 hours, 100,000 rows per symbol per data type, periodic cleanup). Change `AUTOTRADER_MICRO_RETENTION_HOURS` and `AUTOTRADER_MICRO_ROW_CAP` within documented bounds if needed. It is not a permanent archive. Candles and audit events are untouched. No cleanup occurs when collection is disabled. Do not interpret fresh local receipt of book updates as verified exchange-time freshness.

## Tests

Backend: `cd backend`, then activate the virtual environment or use its Python executable: `python -m pytest`, `ruff check .`, `mypy app`. Frontend: `cd frontend`, then `npm test` and `npm run build`. CI also exercises Compose. Dependencies are locked with integrity hashes. CI and Docker install from the committed lockfiles. Regenerate backend lockfiles with `uv pip compile pyproject.toml --universal --generate-hashes -o requirements.lock` and `uv pip compile pyproject.toml --extra dev --universal --generate-hashes -o requirements-dev.lock`; use `npm install` to refresh the frontend lockfile only during reviewed dependency changes. Run `npm audit --audit-level=low` after frontend dependency changes.

## Documentation

- [Requirements](docs/requirements/M0.md)
- [Architecture and decisions](docs/architecture/M0.md)
- [Development protocol](CONTRIBUTING.md)
- [M2 market data design and acceptance](docs/milestones/M2.md)
- [Milestone tracker](docs/milestones/PROGRESS.md)
- [Development log](docs/DEVELOPMENT_LOG.md)
- [Security policy](SECURITY.md)

No software licence is granted; keep this repository private.
