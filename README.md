# AutoTrader AI

**Already running Paper accounts?** Leave the original terminal open.
Use [Horizon lab](docs/USER_GUIDE.md#compare-forecasts-in-horizon-lab)
in a second window to compare ten forecast periods, missed opportunities,
trading costs and the same account balances. It uses the saved run
without opening another market feed. [M13.1](docs/milestones/M13_1.md)
remains open pending Windows checks.

AutoTrader AI is a private research project. Each independent
simulated account starts with **AUD 50**. No real money is involved.

**Milestone 13 (M13) is open.** Chris approved a separate
[Windows paper simulator](docs/milestones/M13_FORWARD.md) for ongoing
public prices, simulated purchases and sales, and automatic research
updates. The owner starts it locally. Native Windows verification is
pending. The read-only dashboard tracks cash, holdings and net worth
together while you compare strategies. No qualification credit, broker
connection, real orders or automatic promotion.

**First owner test with live prices.** Chris approved [one 30-minute
Windows session](docs/milestones/M13_OBSERVER.md). Market watch shows
BTC, ETH and USDT/AUD with interactive charts, sources, age and gaps.
Chris saw prices on his PC. That single permission is used. The
[private account replay](docs/milestones/M13_REPLAY.md) can compare
twelve independent AUD 50 accounts from the closed recording. It
estimates trades and costs. It cannot confirm fills. The separate
practice examples below use invented data.

## Start here

| What you want to do | Where to go |
|---|---|
| Watch paper accounts learn on incoming prices | Use [Paper accounts](docs/USER_GUIDE.md#follow-paper-accounts-on-live-prices). Check the [pause and stop instructions](docs/USER_GUIDE.md#pause-and-resume-the-simulation) before you start. |
| Open the practice dashboard for the first time | Follow the [Windows practice guide](docs/USER_GUIDE.md). It includes screenshots and shutdown instructions. |
| Watch the six accounts change | Open [Accounts > Tracker](docs/USER_GUIDE.md#follow-the-synthetic-tracker). Choose **Preview** to compare balances, trades and charts without a backend. |
| Keep a replay running when you close the browser | Use the [local publisher](docs/milestones/M13.md) with **Follow local**. It stops at the end of the example. |
| Compare the two midnight results | Follow the [Windows exercise](docs/USER_GUIDE.md#compare-the-two-midnight-results). Check which results have enough evidence. |
| Inspect the day change on a chart | Open [Profit lab > Midnight](docs/USER_GUIDE.md#inspect-the-midnight-chart). Compare records 14 and 15 at the same Brisbane time. No backend is required. |
| Follow a purchase or sale through midnight | Use [Midnight > Orders](docs/USER_GUIDE.md#follow-an-order-across-midnight). Check reserved cash and the confirmed result. |
| See what a late order reply can explain | Inspect [Later evidence](docs/USER_GUIDE.md#inspect-a-late-reply). The original result stays unavailable. |
| See the account after a confirmed reply | Inspect the [next interval](docs/USER_GUIDE.md#inspect-the-next-interval). A new valuation cannot fill an earlier gap. |
| Compare exit checks every 500 ms, 1 s or 2 s | Open [Adaptive exit comparison](docs/USER_GUIDE.md#compare-exit-review-times) in Exit lab. Check both gains and missed sales. |
| Check whether a tighter trailing exit helps | Compare [matched pullbacks](docs/milestones/M13_TRAILING.md) after costs. No setting changed. |
| Check two daily results for one continuing account | Run the [synthetic risk and performance check](docs/USER_GUIDE.md#check-the-integrated-midnight-results). Inspect the missing-close example. |
| Check the qualification requirements | Read the [M13 walkthrough](docs/USER_GUIDE.md#how-i-would-use-this-in-m13) and the [tracking and chart plan](docs/milestones/M13_MONITORING.md). |

### What the midnight tests show

The [Brisbane midnight exercise](docs/milestones/M13_BOUNDARY.md) checks
whether a continuing account keeps its decisions after an interruption.
In all 16 cases, the original simulator withheld the return. The available
observations could not establish the account value at the start of the new day.

The separate [midnight prototype](docs/milestones/M13_PROTOTYPE.md)
has a complete record of invented events. After two days at baseline
costs, the estimated account value fell to AUD 49.80807890 for Bitcoin
(BTC) and rose to AUD 50.07556313 for Ether (ETH). Both accounts still
hold the asset. Neither sold it, so realised profit is zero.
These examples cannot establish profitability.

The [integrated check](docs/milestones/M13_INTEGRATION.md) now uses
the risk engine and the performance engine on the same eight examples.
A price update at midnight belongs to the new day. It cannot replace
the previous day's closing balance. Six additional examples show why
a result can be unavailable.

A future trial requires at least 30 accepted learning days. The candidate
must then remain fixed for at least 60 further paper trading days and
500 legitimate simulated trades. All other [qualification requirements](docs/requirements/M0.md#simulation-accounts-and-qualification)
still apply. The forward research run cannot qualify or promote a model.

## Safety limits

- Do not start another [observation](docs/milestones/M13_OBSERVER.md).
- Use only synthetic inputs for development tests. Keep the one approved offline recording study on the owner PC.
- Keep each account separate.
- Keep all safety limits in effect.
- Keep all practice collectors off. Do not start any additional session.
- Do not start autonomous learning or an operational paper trading service.
- Do not place orders or connect a broker account.
- Do not enable live trading or use real funds.
- Keep the dashboard and the API on this computer.
- Keep earlier databases and evidence intact.

## Windows quick start

For the completed recording, follow the [private comparison guide](docs/milestones/M13_REPLAY.md).
Do not repeat the original start procedure.

**Warning.** An old checkout can contain private records or collector
settings. Use a new copy of the repository. Keep all collectors off.
If a command fails, stop the procedure. See the [Windows instructions](docs/USER_GUIDE.md#open-a-separate-practice-copy).

| Component | Required software |
|---|---|
| Dashboard | Node.js 22 LTS, version 22.12 or later in that series |
| Native backend and Python exercises | Python 3.12 or 3.13 |
| Git checkout | Git |

### Prepare the native backend

Skip this section for **Preview** and **Profit lab**. The **Local system**
and **Follow local** views require a backend. The Python exercises require
the prepared environment only.

**Warning.** The service displays a private access code.
Do not put the code in a message, file, web address or screenshot.

1. Open a private PowerShell window in the repository root.
2. Make sure that recording, redirection and screen sharing are off.
3. If you have only Python 3.13, use `py -3.13` in the second command.
4. Run each command in sequence.

   ```powershell
   cd backend
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements-dev.lock
   ```

5. For **Local system** or **Follow local**, start the local service.

   ```powershell
   .\.venv\Scripts\python.exe -m app.local
   ```

The launcher uses a separate SQLite practice database. The code is valid
for up to one hour. Leave this window open while you use the service.
If you expose the code, [stop the service and report the incident](SECURITY.md#if-someone-can-see-the-access-code).

### Open the dashboard

1. Open a separate PowerShell window in the repository root.
2. Run each command.

   ```powershell
   cd frontend
   npm ci
   npm run dev
   ```

3. If the address is in use, stop. Do not stop an unknown process.
4. Open http://127.0.0.1:5173 on this computer.
5. Check that the dashboard shows **Live trading off**.
6. If this message is missing, stop the practice session.
7. For a service check, [unlock Local system](docs/USER_GUIDE.md#check-the-local-services) with the temporary code.
8. For **Follow local**, use the [publisher instructions](docs/USER_GUIDE.md#follow-a-separate-local-replay).

The bundled account examples and **Profit lab** need no access code.
The API requires authentication except for its minimal health check.
It has no interactive documentation page.

### Stop the practice session

1. Lock any protected view.
2. Press **Ctrl+C** in each window that runs a practice process.
3. Keep the practice files and journals.

## PostgreSQL via Docker Compose (alternative)

Use this alternative for a separate local PostgreSQL practice environment.
Use the native backend for **Follow local**.

**Warning.** The `.env` file contains a database password. Do not commit it.
Do not remove evidence volumes. If a command fails, stop this procedure.

1. Use a new checkout and a separate disposable Compose project.
2. Copy `.env.example` to `.env`.
3. Replace the database password with a random URL-safe value.
4. Make sure that all collectors are off.
5. Run `docker compose up --build -d`.
6. Open http://127.0.0.1:5173 on this computer.
7. For the diagnostics code, follow the [private Compose instructions](docs/milestones/M11.md#compose-and-verification).
8. To stop the services, run `docker compose down`.

The M11 store uses a separate volume. The database has no published port.
The dashboard and API use local loopback addresses.

## Earlier studies and results

All research approvals below apply only to the stated offline work.
The dashboard displays saved reports. Separate tests check simulated fills.

| Milestone | What the evidence shows |
|---|---|
| [M3 simulator review](docs/milestones/M3_ACCEPTANCE.md#m3-decision-for-the-offline-simulator) | The approval covers offline simulation only. |
| [M4 risk engine](docs/milestones/M4.md#try-the-offline-example) | The engine passed synthetic checks. **The historical comparison failed.** The [M4 decision](docs/milestones/M4_ACCEPTANCE.md#m4-decision-for-the-offline-simulator) preserves that result. |
| [M5 observations](docs/milestones/M5.md#worked-example) | Fourteen calculations can reuse the same few trades and order books. The [sampling comparison](docs/milestones/M5.md#sampling-and-recovery) shows recovery times and missed trades after an outage. The [M5 review](docs/milestones/M5_ACCEPTANCE.md) covers synthetic observations only. |
| [M6 backtest](docs/milestones/M6.md) | Compare fixed requests with cash and a simulated BTC purchase. Fees and delays can change results. The [M6 review](docs/milestones/M6_ACCEPTANCE.md) identifies limits on the evidence. |
| [M7 strategies](docs/milestones/M7.md) | Momentum and mean reversion both lost money on the test trades. Compare them with cash and passive BTC and ETH holdings. The [M7 review](docs/milestones/M7_ACCEPTANCE.md) approves neither rule for activation. |
| [M8 machine learning](docs/milestones/M8.md) | The simple success-rate forecast had a smaller error than the challenger. The study tests what happens when a price pattern reverses. The [M8 review](docs/milestones/M8_ACCEPTANCE.md) covers experiments only. |
| [M9 optimisation](docs/milestones/M9.md) | None of six alternatives beat the earlier success rate. Higher costs and longer delays turned a hypothetical gain into a loss. The [M9 review](docs/milestones/M9_ACCEPTANCE.md) promoted no model. |
| [M10 dashboard](docs/milestones/M10.md) | Six accounts share the same observation times. **Learning** is a separate study. The [M10 review](docs/milestones/M10_ACCEPTANCE.md) identifies what remains unverified. |
| [M11 reliability and security](docs/milestones/M11.md) | Local checks use temporary codes and verified audit records. The [M11 review](docs/milestones/M11_ACCEPTANCE.md) covers restart tests, automatic handling of interrupted checks and remaining production limits. |

### Explore Profit lab

| Dashboard view | What to compare | Evidence limits |
|---|---|---|
| [Midnight](docs/USER_GUIDE.md#inspect-the-midnight-chart) | [M13](docs/milestones/M13_INTEGRATION.md) compares eight complete histories and six withheld results. Inspect the previous close and the next price in sequence. | Each example uses a separate synthetic account. No sale occurs. The chart earns no credit. |
| [Compare markets](docs/USER_GUIDE.md#compare-markets) | [M12](docs/milestones/M12.md) compares costs for crypto, US and ASX shares, an ETF, foreign exchange and a commodity. Each row uses one quantity and the same AUD 50. | The [M12 review](docs/milestones/M12_ACCEPTANCE.md) explains the 49 rows. No funds move. |
| [Exit lab](docs/USER_GUIDE.md#compare-exits) | [M12.1](docs/milestones/M12_1.md) compares eight policies on the same purchases. Inspect each sale, its earlier estimate and a missed limit. | The [exit review](docs/milestones/M12_1_ACCEPTANCE.md) shows the effect of a missed sale and a single rising price path. No rule or model is active. |
| [ML lab](docs/USER_GUIDE.md#compare-machine-learning-accounts) | [M12.2](docs/milestones/M12_2.md) compares predictions and outcomes across 16 accounts under changing conditions. Each episode starts at AUD 50. The simple reference had the smallest forecast errors. | The [machine learning review](docs/milestones/M12_2_ACCEPTANCE.md) explains two XGBoost comparisons, excluded dependencies and why a positive average did not establish profitability. |
| [Competition](docs/USER_GUIDE.md#compare-competing-models) | [M12.3](docs/milestones/M12_3.md) compares nine accounts in a finite replay. Follow the rule version or cash choice, open positions, losses and changes in forecast error. | The [competition review](docs/milestones/M12_3_ACCEPTANCE.md) separates realised sales from open positions. The adaptive choice lost money. Consensus did not qualify. |

## Historical market data reference

**Do not run the collection commands in this section.** Keep all
collection switches off. Do not use account keys or remote access.
The current practice launchers reject enabled collectors.

The following settings, commands and endpoints document earlier M2
and M3 checks. They remain here to explain older evidence.

### Market data in M2

The default configuration was offline and used paper mode. The earlier
PowerShell test used this setting before backend startup.

```powershell
$env:AUTOTRADER_MARKET_DATA_ENABLED = "true"
```

The Compose equivalent used `AUTOTRADER_MARKET_DATA_ENABLED=true` in
the local `.env` file and `docker compose up --build -d` to recreate
the containers. The feed needed no exchange API key, account, deposit
or trading permission. Availability depended on the network and region.
Do not bypass provider restrictions.

The dashboard showed BTCUSDT and ETHUSDT prices in USDT, data age and
completed one-minute candles. No trading signal came from these displays.
The earlier API included two read-only endpoints.

- `GET /api/market-data/status`
- `GET /api/market-data/candles?symbol=BTCUSDT&limit=100`

Removing the flag or setting it to false disabled the feed after a restart.

### Optional higher-resolution data

With the primary collector enabled, the earlier backend used
`$env:AUTOTRADER_MICRO_DATA_ENABLED = "true"` in PowerShell.
The Compose equivalent used `AUTOTRADER_MICRO_DATA_ENABLED=true` in
`.env` and recreated the services. This option added aggregate trades
and samples of the best bid and ask. It used no exchange account and
had no live execution capability.

- `GET /api/market-data/micro/status`
- `GET /api/market-data/micro/trades?symbol=BTCUSDT&limit=100`
- `GET /api/market-data/micro/quotes?symbol=BTCUSDT&limit=100`

The cache periodically removed old and excess rows. The default targets
were 24 hours and 100,000 rows per symbol and data type. The settings
were `AUTOTRADER_MICRO_RETENTION_HOURS` and `AUTOTRADER_MICRO_ROW_CAP`.
This temporary cache left candles and audit events intact. Cleanup stops
when collection is off. A recent local receipt cannot verify the age
of a book update at the exchange.

### Optional depth and AUD reference

The primary collector supported the following optional settings.
All default to off. The earlier quote tests required database migrations
through Alembic revision `0008`.

| Historical setting | Purpose and limits |
|---|---|
| `AUTOTRADER_DEPTH_DATA_ENABLED=true` | Sample the top 20 levels of the known, sequence-checked order book about every five seconds. The full exchange book was unavailable. The default targets were 24 hours for `AUTOTRADER_DEPTH_RETENTION_HOURS` and 10,000 rows for `AUTOTRADER_DEPTH_ROW_CAP`. |
| `AUTOTRADER_AUD_REFERENCE_ENABLED=true` | Estimate AUD values for BTCUSDT and ETHUSDT from recent public Kraken USDT/AUD trades. A stale input suppressed the estimate. |
| `AUTOTRADER_AUD_QUOTE_ENABLED=true` | With market data and the AUD reference enabled, sample Kraken bids and asks. The dashboard preferred a recent trade, identified a midpoint fallback and suppressed conflicting inputs. |
| `AUTOTRADER_AUD_BOOK_ENABLED=true` | With Kraken quotes enabled, add public Independent Reserve USDT/AUD book snapshots. See [quote selection](docs/milestones/M2.md#independent-quote-coverage). |
| `AUTOTRADER_AUD_STREAM_ENABLED=true` | With market data and the AUD reference enabled, show receipt age for Kraken trade updates and the median lead over REST for trades seen on both connections. Kraken counted as one venue. An active connection alone could not establish freshness. |
| `AUTOTRADER_AUD_VENUES_ENABLED=true` | With market data and the AUD reference enabled, compare public trades from Independent Reserve, BTC Markets, CoinJar and OKX. Midpoint corroboration also required quotes. A single unconfirmed backup could not supply a conversion. See [selection rules](docs/milestones/M2.md#independent-aud-trades). |

The first two settings also appeared as
`$env:AUTOTRADER_DEPTH_DATA_ENABLED = "true"` and
`$env:AUTOTRADER_AUD_REFERENCE_ENABLED = "true"` in PowerShell.
Compose used the local `.env` file. The checks had no account or trade access.

For earlier reports, read `selected_source`, `basis`,
`selected_aud_per_usdt` and `selected_event_ms` together.
The original `rate` field contains only the Kraken trade.
Check `trade_fresh` before you interpret this field.
Use `quote_source` and `quote_usable` to check coverage across venues.
The [archive guide](docs/milestones/M2_REPLAY.md) describes coverage
checks and manual repair.

The earlier read-only endpoints were as follows.

- `GET /api/market-data/depth/status`
- `GET /api/market-data/depth/history?symbol=BTCUSDT&limit=20`
- `GET /api/market-data/coverage?symbol=BTCUSDT&minutes=240`
- `GET /api/market-data/aud/status`
- `GET /api/market-data/aud/history?limit=20`

AUD history defaulted to Kraken. The optional `source` values were
`kraken_spot`, `independent_reserve`, `btc_markets`, `coinjar` and
`okx_spot`. Backup rows kept `native_id` as text.

### Independent price reference and failover

The optional `AUTOTRADER_REDUNDANT_REFERENCE_ENABLED=true` setting
required the primary and microstructure collectors. It checked Kraken
Spot BTC/USDT (native XBTUSDT) and ETH/USDT every five seconds. It also
enabled independent public OKX Spot aggregate trade streams for BTC-USDT
and ETH-USDT. The collector checked equivalent instrument metadata
and kept the source of each trade. The OKX cache sampled at most one
observation per second per symbol. Retention applied separately to
each venue and symbol.

Each backup had to agree with Binance independently. Both observations
had to be fresh and no more than 15 seconds apart. The allowed price
difference came from `AUTOTRADER_REFERENCE_MAX_DEVIATION_BPS`, with
a range of 10 to 100 basis points and a default of 100. A disagreement
between comparable venues suppressed the selected reference and
invalidated the agreement.

A backup remained selected during a primary outage while it was eligible.
It expired 120 seconds after the last qualifying observation and could
not drift beyond the limit from the last agreed primary price. If the
backup lost eligibility, the freshest independently qualified backup
could take its place. Selection returned to the primary only after
five seconds of recovery.

Never use a backup to replace Binance execution data, history, volume,
quotes, depth or feed health. All collection switches default to off.

- `GET /api/market-data/reference/status` reported venue eligibility, source, age, agreement and transition counts.
- `GET /api/market-data/reference/history?symbol=BTCUSDT&limit=20` returned samples with the native instrument, trade ID, quote asset and timestamps. Optional filters were `source=kraken_spot` and `source=okx_spot`. These samples do not form a continuous archive.

### Offline archive and replay

The [M2 archive guide](docs/milestones/M2_REPLAY.md) describes export,
verification and replay of limited observation periods. The local tool
preserves the venue, exact prices and delayed arrival times. The endurance
test checked temporary replay segments after the collector stopped.
Keep all market files private.

### Owner Windows verification

The [Windows owner check](docs/milestones/M3_ACCEPTANCE.md#windows-owner-check-on-pr-63)
and [separate market hour](docs/milestones/M3_ACCEPTANCE.md#windows-developer-hour-on-pr-68)
passed. The check paired 30 minutes of public prices with a separate
AUD 50 simulation. The earlier [M2 procedure](docs/milestones/M2_ACCEPTANCE.md)
checked market data alone. These checks do not verify the new M13
prototype on the owner's computer.

Do not repeat these checks. Keep the [Windows instructions](docs/milestones/M3_ACCEPTANCE.md#windows-verification-after-merge)
for reference. Share only the copied summary. Keep the private journals
and database on your computer.

### Optional developer market-data soak

**Do not run this command.** The earlier test connected to public feeds.
It used the locked development environment in the backend directory.
It created a temporary database and removed it on exit.

```powershell
.\.venv\Scripts\python.exe -m scripts.market_data_soak --seconds 1800 --warmup-seconds 60
```

The test measured polling health, overall backup readiness, individual
provider status, storage and CPU use. It checked host and network
behaviour. It could not trade. A failure requires investigation of
connectivity and data quality. Do not bypass location restrictions.
Do not use a funded account.

## Tests

Use the locked development environment and synthetic data only.
If a check fails, stop. Keep the test result for review.

1. Open PowerShell in `backend`.
2. Activate the virtual environment.
3. Run each check.

   ```powershell
   python -m pytest
   ruff check .
   mypy app scripts
   ```

4. Open PowerShell in `frontend`.
5. Run the dashboard checks.

   ```powershell
   npm test
   npm run build
   ```

Continuous integration also checks Docker Compose. CI and Docker install
dependencies from the committed lockfiles with integrity hashes.

### Dependency changes

Update lockfiles only during a reviewed dependency change.

- In `backend`, use `uv pip compile pyproject.toml --universal --generate-hashes -o requirements.lock` and `uv pip compile pyproject.toml --extra dev --universal --generate-hashes -o requirements-dev.lock`.
- In `frontend`, use `npm install` to refresh the lockfile. Run `npm audit --audit-level=low` after a frontend dependency change.

## Documentation

- [Requirements](docs/requirements/M0.md)
- [Architecture and decisions](docs/architecture/M0.md)
- [Development protocol](CONTRIBUTING.md)
- [Documentation guide](docs/DOCUMENTATION.md)
- [M2 market data design and acceptance](docs/milestones/M2.md)
- [M2 acceptance matrix](docs/milestones/M2_ACCEPTANCE.md)
- [Milestone tracker](docs/milestones/PROGRESS.md)
- [Development log](docs/DEVELOPMENT_LOG.md)
- [Security policy](SECURITY.md)

Keep this repository private. No software licence is granted.
