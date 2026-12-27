# AutoTrader AI

**M13 engineering is in progress. No forward trial has started.** Try [Accounts > Tracker](docs/USER_GUIDE.md#follow-the-synthetic-tracker) to follow six independent AUD 50 examples, inspect trades and compare charts. The optional [local publisher and qualification rehearsal](docs/milestones/M13.md) use synthetic data and earn zero credit.

The [Brisbane midnight exercise](docs/milestones/M13_BOUNDARY.md) checks whether a continuing account preserves decisions after interruption. All 16 synthetic cases withheld unsupported returns. No trial or promotion is authorised.

The separate [M13 midnight prototype](docs/milestones/M13_PROTOTYPE.md) demonstrates two-day valuation under complete invented evidence. Compare [the results on Windows](docs/USER_GUIDE.md#compare-the-two-midnight-results). Each position remains open. Realised profit and qualification credit stay at zero.

Private, personal-use research platform. The [M3 acceptance review](docs/milestones/M3_ACCEPTANCE.md#m3-decision-for-the-offline-simulator) covers offline simulation only. The [M4 risk engine](docs/milestones/M4.md#try-the-offline-example) has been verified with synthetic inputs. The [M4 decision](docs/milestones/M4_ACCEPTANCE.md#m4-decision-for-the-offline-simulator) preserves the failed historical comparison. The practice dashboard starts with AUD 50 of simulated capital. It can display offline reports. Simulated fills are tested separately. The dashboard cannot trade, train a model or access a broker account. Keep development services on this computer.

The [M5 acceptance review](docs/milestones/M5_ACCEPTANCE.md) covers synthetic offline observations only. The [M5 offline example](docs/milestones/M5.md#worked-example) shows how 14 calculations can reuse the same few trades and order books. It uses synthetic data and cannot place orders.
The [sampling comparison](docs/milestones/M5.md#sampling-and-recovery) shows when each calculation recovers from a synthetic outage and how many trades it misses at different sampling intervals.

The [M6 acceptance review](docs/milestones/M6_ACCEPTANCE.md) limits the decision to synthetic offline simulation. The [M6 backtest](docs/milestones/M6.md) compares fixed synthetic requests with holding cash and a simulated BTC purchase. It shows how fees and execution delays change the result and when the evidence is insufficient.

The [M7 offline comparison](docs/milestones/M7.md) tests momentum and mean reversion against cash and passive BTC and ETH holdings. Both rules lost more than they gained on the test trades. The [M7 acceptance review](docs/milestones/M7_ACCEPTANCE.md) covers synthetic comparisons only. Neither rule qualifies for activation.

The [M8 machine learning study](docs/milestones/M8.md) tests forecasts on invented prices and checks how they respond when a pattern reverses. The simpler success-rate forecast had lower error than the challenger. The [M8 acceptance review](docs/milestones/M8_ACCEPTANCE.md) covers offline synthetic experiments only. The study cannot place orders or deploy a model.

The [M9 offline comparison](docs/milestones/M9.md) tested six alternatives on fresh synthetic inputs. None beat the earlier success rate. A favourable hypothetical result turned negative when the same choices faced higher costs and longer delays. The [M9 acceptance review](docs/milestones/M9_ACCEPTANCE.md) covers synthetic offline optimisation only. No model was promoted. [Qualification periods](docs/requirements/M0.md#simulation-accounts-and-qualification) remain separate from offline research.

The [customisable simulation dashboard](docs/milestones/M10.md) shows six synchronised synthetic accounts and a separate Learning tab. Try the [M13 walkthrough](docs/USER_GUIDE.md#how-i-would-use-this-in-m13) to see why time alone cannot qualify a candidate. No clocks have started. The current scope permits synthetic data only. Leave all collectors off. Older provider procedures below are historical reference only.

The [M10 acceptance review](docs/milestones/M10_ACCEPTANCE.md) records what was tested, what remains unverified and the limits of synthetic results.

[M11 local reliability and security](docs/milestones/M11.md) adds temporary access codes for Local system, checked audit records, a recovery rehearsal and automatic handling of interrupted checks. The [M13 tracking and chart plan](docs/milestones/M13_MONITORING.md) describes the remaining requirements for a future trial. No trial has started.

The [M11 acceptance review](docs/milestones/M11_ACCEPTANCE.md) explains the scope of each local check and the remaining production limits.

[M12 multi-market comparison](docs/milestones/M12.md) adds **Profit lab > Compare markets**. Explore synthetic costs for crypto, US and ASX shares, an ETF, foreign exchange and a commodity. Each row compares one quantity against the same AUD 50. Nothing is spent. [Try the walkthrough](docs/USER_GUIDE.md#compare-markets) without starting a backend.

The [M12 acceptance review](docs/milestones/M12_ACCEPTANCE.md) explains the 49 comparison rows and the limits of the evidence.

[M12.1 intelligent exit management](docs/milestones/M12_1.md) compares eight exit policies on the same synthetic purchases. In **Profit lab > Exit lab**, [inspect why a rule sold](docs/USER_GUIDE.md#compare-exits), compare the earlier estimate with the fill and explore a missed limit. No rule or model is active. Simulated AUD 50 and all controls remain unchanged.

The [M12.1 acceptance review](docs/milestones/M12_1_ACCEPTANCE.md) shows how a missed sale and a single rising path can change the conclusion.

[M12.2 machine learning and profitability](docs/milestones/M12_2.md) compares 16 synthetic accounts. Choose **Profit lab > ML lab** to [inspect forecasts and outcomes](docs/USER_GUIDE.md#compare-machine-learning-accounts), examine costly mistakes and compare changing market conditions. Each episode starts at AUD 50. No model is deployed. The simple reference had the smallest forecast errors.

The [M12.2 acceptance review](docs/milestones/M12_2_ACCEPTANCE.md) records the two XGBoost comparisons, software excluded by dependency checks and why the positive dashboard mean did not establish profitability.

[M12.3 continuous model evaluation](docs/milestones/M12_3.md) compares nine independent accounts in a finite synthetic replay. In **Profit lab > Competition**, [follow a selector](docs/USER_GUIDE.md#compare-competing-models) as it picks a frozen rule or stays in cash. Inspect versioned decisions, open positions, losses and forecast deterioration. No qualifications, automatic training or activation.

The [M12.3 review](docs/milestones/M12_3_ACCEPTANCE.md) separates realised sales from open positions. See why the adaptive choice lost and why Consensus did not qualify.

**First visit?** Follow the [Windows practice dashboard guide](docs/USER_GUIDE.md) to open the dashboard, try the included example and stop safely.

## Quick start (Windows PowerShell; Python 3.12/3.13, Node 22.12+ (22 LTS), Git)

Start from a new checkout. Use a private backend terminal without recording or redirection. Only Local system requires these backend steps.

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements-dev.lock
.\.venv\Scripts\python.exe -m app.local
```

Keep the one-hour access code private. The launcher uses a new practice database. Leave previous databases and evidence untouched.

If only Python 3.13 is installed, substitute `py -3.13`. Use a second terminal at root:

```powershell
cd frontend
npm ci
npm run dev
```

Open http://127.0.0.1:5173. [Unlock Local system](docs/USER_GUIDE.md#check-the-local-services) with the temporary code. Accounts and Profit lab need no code. The API exposes only a minimal health check without authentication. No interactive API docs are served. SQLite is a local practice fallback.

## PostgreSQL via Docker Compose (alternative)

Use a fresh checkout and a separate disposable Compose project. Copy `.env.example` to `.env` and replace the database password with a random URL-safe value. Never commit it. Keep every collector off. Run `docker compose up --build -d` and open the same local dashboard address. See [private Compose access](docs/milestones/M11.md#compose-and-verification) for the temporary diagnostics code. Stop with `docker compose down`. Keep all evidence volumes. The M11 store has a distinct volume name. The database has no published port. The dashboard and API are bound to loopback on the host.

## Historical market data reference

The remaining provider instructions describe earlier tests. **Do not run collection commands during synthetic-only work.** Practice launchers reject enabled collectors. Earlier environment flags, public endpoints and observer commands below are historical context only. No account keys, market collection or remote access are authorised.

### Market data in M2

The default is offline and paper-only. For read-only public market data, set the following before launching the backend in PowerShell:

```powershell
$env:AUTOTRADER_MARKET_DATA_ENABLED = "true"
```

For Compose, set `AUTOTRADER_MARKET_DATA_ENABLED=true` in the local `.env` file, then recreate the containers with `docker compose up --build -d`. No exchange API key, account, deposit or trading permission is needed. Availability of the public provider is network- and region-dependent; leave disabled if unavailable rather than bypassing restrictions. The dashboard shows BTCUSDT and ETHUSDT prices in USDT, live freshness status and completed one-minute candles. This is not a trading signal. The local API is `GET /api/market-data/status` and `GET /api/market-data/candles?symbol=BTCUSDT&limit=100`. Disable the feed by removing the flag or setting it false and restarting.

### Optional higher-resolution data

With the primary collector enabled, additionally set `$env:AUTOTRADER_MICRO_DATA_ENABLED = "true"` in the backend PowerShell session, or set `AUTOTRADER_MICRO_DATA_ENABLED=true` in the local Compose `.env` and recreate services. This enables aggregate trades and sampled best bid/ask only. No live execution or exchange account is involved. Set all collection switches false for fully offline operation. Read-only endpoints:

- `GET /api/market-data/micro/status`
- `GET /api/market-data/micro/trades?symbol=BTCUSDT&limit=100`
- `GET /api/market-data/micro/quotes?symbol=BTCUSDT&limit=100`

The new higher-resolution cache automatically removes aged/excess rows (default retention target 24 hours, 100,000 rows per symbol per data type, periodic cleanup). Change `AUTOTRADER_MICRO_RETENTION_HOURS` and `AUTOTRADER_MICRO_ROW_CAP` within documented bounds if needed. It is not a permanent archive. Candles and audit events are untouched. No cleanup occurs when collection is disabled. Do not interpret fresh local receipt of book updates as verified exchange-time freshness.

### Optional depth and AUD reference

With primary collection enabled, optionally set `AUTOTRADER_DEPTH_DATA_ENABLED=true` and/or `AUTOTRADER_AUD_REFERENCE_ENABLED=true` (PowerShell: `$env:AUTOTRADER_DEPTH_DATA_ENABLED = "true"`, `$env:AUTOTRADER_AUD_REFERENCE_ENABLED = "true"`; Compose: local `.env`). Defaults false. Depth is the known region of a sequence-validated snapshot, not the full exchange book; sample top 20 every approximately five seconds. Retention targets `AUTOTRADER_DEPTH_RETENTION_HOURS` (default 24) and `AUTOTRADER_DEPTH_ROW_CAP` (10,000). The AUD reference uses Kraken public USDT/AUD recent trade data, an indicative cross-venue approximation for BTCUSDT/ETHUSDT only, suppressed when either input is stale. No account or trade access.

Run Alembic through 0008 before starting the updated service. With AUD and market data enabled, set `AUTOTRADER_AUD_QUOTE_ENABLED=true` to opt into Kraken public USDT/AUD bid and ask sampling. The default is off. The dashboard prefers a recent trade, labels any midpoint fallback and suppresses conflicting inputs. Use `selected_source`, `basis`, `selected_aud_per_usdt` and `selected_event_ms` together. The original `rate` holds only the Kraken trade. Check `trade_fresh` before using it. The [archive guide](docs/milestones/M2_REPLAY.md) documents strict coverage checks and manual repair.

With Kraken quotes enabled, set `AUTOTRADER_AUD_BOOK_ENABLED=true` to add public Independent Reserve USDT/AUD book snapshots. The default is off. Check `quote_source` and `quote_usable` for coverage across both venues. See [quote selection](docs/milestones/M2.md#independent-quote-coverage).

Set `AUTOTRADER_AUD_STREAM_ENABLED=true` alongside market data and AUD reference collection for public Kraken USDT/AUD trade updates. The dashboard shows receipt age and the median lead over REST for trades detected by both connections. Kraken counts as one venue. An active socket alone gives no freshness credit.

For additional public USDT/AUD trades, enable `AUTOTRADER_AUD_VENUES_ENABLED=true` alongside market data and AUD reference collection. Enable quote sampling too for midpoint corroboration. Independent Reserve, BTC Markets, CoinJar and OKX are optional and off by default. A single unconfirmed backup cannot supply a conversion. See [selection rules](docs/milestones/M2.md#independent-aud-trades).

Read-only endpoints:
- `GET /api/market-data/depth/status`
- `GET /api/market-data/depth/history?symbol=BTCUSDT&limit=20`
- `GET /api/market-data/coverage?symbol=BTCUSDT&minutes=240`
- `GET /api/market-data/aud/status`
- `GET /api/market-data/aud/history?limit=20` defaults to Kraken. Optional `source` values are `kraken_spot`, `independent_reserve`, `btc_markets`, `coinjar` and `okx_spot`. Backup rows preserve `native_id` as text.

### Independent price reference and failover

Optional `AUTOTRADER_REDUNDANT_REFERENCE_ENABLED=true` (requires primary and microstructure collectors enabled). This polls public Kraken Spot BTC/USDT (native XBTUSDT) and ETH/USDT every five seconds, validates equivalent instrument metadata and preserves venue-specific trade provenance. Both venues must be fresh and agree within the configurable `AUTOTRADER_REFERENCE_MAX_DEVIATION_BPS` (10-100, default 100 basis points) with timestamps no more than 15 seconds apart before backup is qualified. A fallback expires after 120 seconds from the last qualifying observation, rejects drift from the last agreed primary price, and requires five seconds of primary recovery before switching back. A disagreement suppresses the selected reference. The same flag also enables independent OKX Spot public aggregate-trade WebSocket streams for BTC-USDT and ETH-USDT. Each backup independently earns agreement with Binance; any comparable venue disagreement suppresses the reference and invalidates agreement. OKX cache samples at most one observation per second per symbol; retention applies per venue and symbol. A qualified backup remains selected during a primary outage until it becomes ineligible; thereafter the freshest independently qualified backup may be selected. No backup may substitute for Binance execution data, history, volume, quotes, depth, or feed health. All switches remain false by default.

- `GET /api/market-data/reference/status`: independent reference and venue eligibility, source, age, agreement and transition counters.
- `GET /api/market-data/reference/history?symbol=BTCUSDT&limit=20`: sampled venue-specific trade observations (optional `source=kraken_spot` or `source=okx_spot`) with native instrument, trade ID, quote asset and timestamps; not a continuous archive.

### Offline archive and replay

Use the [M2 archive guide](docs/milestones/M2_REPLAY.md) to export, verify and replay bounded observation windows from the collector database. The local CLI preserves venue identity, exact prices and delayed arrival times. Keep all market files private. The endurance test now verifies temporary replay segments after collector shutdown.

### Owner Windows verification

The [Windows owner check](docs/milestones/M3_ACCEPTANCE.md#windows-owner-check-on-pr-63) and [separate market hour](docs/milestones/M3_ACCEPTANCE.md#windows-developer-hour-on-pr-68) passed. No repeat is needed. Keep the [Windows instructions](docs/milestones/M3_ACCEPTANCE.md#windows-verification-after-merge) for future verification. The check pairs 30 minutes of public prices with a separate AUD 50 simulation. Share only the copied summary. Keep the private journals and database on your PC. The earlier [M2 procedure](docs/milestones/M2_ACCEPTANCE.md) checks market data alone.

### Optional developer market-data soak

Run from the backend directory using the locked development virtual environment. This connects to public feeds only and uses a temporary database, never your normal data. It reports poll health (including overall qualified backup readiness, plus per-provider diagnostic readiness) and temporary storage/CPU measurements and removes the temporary database at exit. Example PowerShell command:

```powershell
.\.venv\Scripts\python.exe -m scripts.market_data_soak --seconds 1800 --warmup-seconds 60
```

Useful for host/network validation; failure means investigate provider connectivity and quality, not bypass location restrictions or use a funded account. No automatic trading is possible.

## Tests

Backend: `cd backend`, then activate the virtual environment or use its Python executable: `python -m pytest`, `ruff check .`, `mypy app scripts`. Frontend: `cd frontend`, then `npm test` and `npm run build`. CI also exercises Compose. Dependencies are locked with integrity hashes. CI and Docker install from the committed lockfiles. Regenerate backend lockfiles with `uv pip compile pyproject.toml --universal --generate-hashes -o requirements.lock` and `uv pip compile pyproject.toml --extra dev --universal --generate-hashes -o requirements-dev.lock`; use `npm install` to refresh the frontend lockfile only during reviewed dependency changes. Run `npm audit --audit-level=low` after frontend dependency changes.

## Documentation

- [Requirements](docs/requirements/M0.md)
- [Architecture and decisions](docs/architecture/M0.md)
- [Development protocol](CONTRIBUTING.md)
- [M2 market data design and acceptance](docs/milestones/M2.md)
- [M2 acceptance matrix](docs/milestones/M2_ACCEPTANCE.md)
- [Milestone tracker](docs/milestones/PROGRESS.md)
- [Development log](docs/DEVELOPMENT_LOG.md)
- [Security policy](SECURITY.md)

No software licence is granted; keep this repository private.
