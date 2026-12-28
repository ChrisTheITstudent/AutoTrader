# Development log

## 2026-12-16 (Brisbane) - M1 foundation

- Searched both connected GitHub accounts for AutoTrader; no accessible matching repository returned. Connector has no repository creation action. No remote changes made.
- Local Git baseline and feature/m1-foundation created; private publication pending.
- Environment: Python 3.13.5, Node 22.16.0, npm 10.9.2, Git 2.47.3. FastAPI 0.128.2, SQLAlchemy 2.0.50, Alembic 1.18.4, pytest 9.0.2 available. Owner PC not inspected.
- Created backend, migrations, tests, frontend, Compose, CI, permanent M0 documentation, development protocol, security policy and PR/issue templates.
- Backend tests: 11 passed; Python compileall passed. Live HTTP smoke: health, status and audit returned successful responses against migrated SQLite. Live mode rejected; order submission absent. No real broker credentials or orders.
- npm registry DNS unavailable; React dependencies not installed; frontend build/test, lockfile, dependency audit pending. Docker, psycopg, Ruff and mypy unavailable here; PostgreSQL integration, Compose, lint/type checks pending. CI workflow created but not executed. No production runtime verified.
- AI self-review: fail-closed paper configuration, no order endpoints, loopback publishing, minimal allowlisted audit payload, migration required; diff whitespace check passed. Remaining issues: no auth or tamper-evidence, no lockfiles/pinned container digests or full security scan, no remote CI evidence. Local-only use; review and CI gate before merge. No formal GitHub PR or independent approval yet.
- M1 remains in progress; next: create private remote, publish branches, lock dependencies, validate CI and owner environment, review PR before merge. M2 not started.

## 2026-12-17 (Brisbane) - M1 publication and validation

- Restored original Git bundle (foundation `d6b03e7`). Confirmed repository `ChrisTheITstudent/AutoTrader` is private with write access; bootstrapped remote README, established `main` and `feature/m1-foundation`. Default branch reported by GitHub as `VirtualClerk`; `main` remains intended integration branch. Original Git tree matched remote tree exactly (`75708d273c9db712ebe48a5456c99b79a8c81e2a`). Remote commit IDs differ because the repository was bootstrapped via the connector rather than a direct Git push; original history retained in the saved bundle.
- Opened PR #1 against main. Initial GitHub Actions workflow run 49890504684: backend, frontend and Compose/PostgreSQL succeeded.
- Local Python 3.12 environment: clean install, Ruff, mypy, 11 pytest tests passed. Local Node 24: frontend one unit test and TypeScript/Vite build passed. CI targets Node 22. Original npm audit found 2 critical and 1 moderate dependency vulnerabilities; updated Vitest from 3 to 5.1.2 and Vite to compatible 6.4.6. Clean npm ci, test and production build passed; npm audit reported zero known vulnerabilities.
- Generated universal hashed Python runtime/development locks and npm lockfile. Fresh locked Python install, Ruff, mypy and 11 tests passed. pip-audit against locked development requirements reported no known vulnerabilities. Integrated locked installs and dependency scans into CI, locked Docker build dependencies, set job timeouts, and asserted paper-only flags in Compose smoke check. No change to financial scope, capital, mode or risk policy.
- Remaining: validate CI for hardened commit, confirm default branch settings and branch protection availability, verify owner's Windows runtime. GitHub review required before merge; container image digests/security scans and full production security controls remain future hardening. No live execution.

## 2026-12-19 - M1 accepted

- Owner Windows smoke test PASS on reviewed head fc7332c9a80bda1257b124d22afb6b89d5289c24. Docker 29.7.2 built both images, PostgreSQL healthy, dashboard HTTP 200, startup audit persisted, paper mode and both execution flags false. Disposable test containers and volume removed.
- Confirmed main default/private, AI review recorded, all three CI jobs succeeded. Owner explicitly authorised merge; PR #1 merged as 77159ab12ab2f428b9104a362d0e1cf5e21641cf. Branch protection unverified. No trading or funds committed.
- M2 started on feature/m2-market-data.

## 2026-12-19 - M2 initial implementation

- Implemented optional public Binance Spot REST discovery/backfill and combined WebSocket one-minute kline feed. BTCUSDT/ETHUSDT only by default; no credential routes or private API calls. Normalised data, idempotent closed bar persistence, bounded history, freshness, reconnect backoff and state audit events. Introduced migration 0002, status/history APIs and dashboard monitoring.
- Updated locked dependencies and Compose settings; CI explicitly tests offline default. Development connected smoke test passed: public discovery, REST history, WebSocket messages, migrated SQLite persisted both symbols, status streaming and fresh; execution stayed disabled. No exchange account contacted and no real funds used.
- M2 tests and self-review cover strict parsing, timestamp/decimal validation, duplicate bars, stale events, gaps, read-only endpoints and fail-closed defaults. Remaining limitations: provider single point of failure, one-minute data only, no archive-completeness or retention guarantee, no Windows M2 connected verification, no influence/learning engine.

## 2026-12-19 - M2 continuation

- Reverified exact reviewed PR #2 head a9d62793aece947fa0be9b4266d73cef65052fa5, CI run 50430700180 (backend, frontend, Compose successful), and recorded AI review. Owner explicitly approved merge; merged PR #2 as 2f2c87234dd3d2f094c09ceecade9fef16715178. Created feature/m2-market-data-quality from merge.
- Added optional public aggregate trade and sampled top-of-book collector with strict parsing, independent freshness, bounded batched persistence, read-only status/history, migration 0003, retention time/row targets and deletion-count audit. Existing candle/audit records untouched. Added single-request bounded aggregate ID gap repair and up to two requests for missing candle ranges. Gap warnings remain for unresolved intervals. No execution or account access, no new dependencies, no new paid resources.
- Local 39 backend tests, Ruff, mypy, frontend test and build passed. Connected SQLite smoke passed BTCUSDT and ETHUSDT trade/quote freshness and persisted data; execution disabled. Actual read-only REST aggregate-ID and candle-range requests passed. Final offline tests cover index/pruning-audit and readiness refinements. Added CI synthetic write, deduplication, retention and candle preservation on PostgreSQL.
- Known limitations: aggregate rather than individual trades; sampled best bid/ask only (no exchange quote timestamp, no reconstructed depth); bounded historical recovery and periodic retention; archival completeness, multi-provider failover, FX conversion, broader markets, Windows connected smoke, operational soak and tamper-evident audit remain open. M2 not complete. No live trading.

## 2026-12-19 - M2 depth, coverage and AUD reference increment

- Revalidated PR #3 approved exact head 882cd5e805777ad04447dc9a5df1bdb59a3e27b9, CI run 50433978501 and AI review; merged as f80182d7bbc677164dd6ad776e47f5388151e922. Created feature/m2-order-book-depth.
- Built bounded sequence-validated depth snapshot/diff flow, per-symbol resync, freshness, known-region bounds and sampled top 20 archive (migration 0004). Added stored closed-minute coverage reporting, public timestamped Kraken USDT/AUD reference (migration 0005), exact decimal indicative AUD for supported USDT pairs with stale suppression; explicit opt-in, no live execution, no funded account, no added packages or paid services.
- Local 68 backend tests, Ruff, mypy and frontend test/build passed. Connected migrated SQLite smoke passed real public Binance depth for both symbols, persisted levels, two-minute candle coverage, real Kraken reference and indicative AUD, with execution/learning flags false. Added offline synthetic PostgreSQL CI paths for depth and AUD data plus coverage.
- Added temporary SQLite opt-in market-data soak command for host health/CPU/temporary file measurements; results recorded in PR. Remaining: prolonged runtime on owner's Windows/network, full archive, independent same-instrument failover policy and adapter, other quote currencies and markets. No claim of live readiness or complete M2.

## 2026-12-19 - M2 redundant reference increment

- Revalidated owner-approved PR #4 head d0d37b3a35a1155bc47ecc3866e0e2e7c6d48753, review and all CI jobs in run 50435761221; merged as 56daabd21384c6130fc6bf6fb57deffb2715b0d6. Created feature/m2-redundant-price-reference.
- Implemented public Kraken same-instrument trade reference with verified native pair mapping, independent worker/backoff, separate bounded cache, and conservative agreement/freshness/drift failover plus hysteresis and disagreement circuit breaker. Added selection/error audit, dashboard and history/status; expanded offline PostgreSQL smoke and public-only soak. No Binance execution-data substitution or changes to risk, capital, paid resources or execution configuration.
- Local 85 backend tests, Ruff, mypy, frontend test/build passed. Connected soak and remote CI results to be recorded on PR. Operational acceptance and data-archive limitations tracked in M2_ACCEPTANCE.md. No live trading.

## 2026-12-19 - M2 multi-backup streaming redundancy increment

- Revalidated approved PR #5 head b749d4a0b25a5541980c0fe05348f607c3de9afa, recorded review and all three successful jobs in CI 50437297090. Merged as 30dc90aca075fe1fdcf90031004956c0d546506b on owner approval. Prior operational soak failed: redundancy readiness 43.33%, reference 100%, candles/AUD 86.67%; M2 remains open.
- Public metadata verified for OKX and Coinbase BTC/USDT and ETH/USDT. Short public WebSocket probe confirmed active OKX aggregate trades and Kraken acknowledged subscriptions without trade updates in the probe. Chose only OKX for the additional backup, keeping Kraken REST independent. Implemented exact public instrument and event validation, bounded WebSocket session/reconnect, per-source qualification and conservative disagreement breaker. Preserved provenance; source-isolated retention, sampled cache; no new schema or dependency.
- Expanded dashboard, acceptance matrix, offline tests and PostgreSQL CI; soak records both per-provider readiness and overall qualified backup availability. Thresholds remain unchanged. Operational results and exact CI head to be recorded in PR #6. No live/paper trades or learning activated.
- First integrated soak exposed a race in the diagnostic utility: SQLite can remove a transient journal between glob and stat. Fixed with a missing-file tolerant measurement and regression test; restarted soak. This was a diagnostic failure, not proof of market feed failure. Added optional source-filtered history and coordinator-level simulated backup switch/disagreement tests.

## 2026-12-20 - M2 endurance and historical replay

- Rechecked owner-approved PR #6 head 5d6580ef878b0264f97f4fc48b8f0fd00622aaa1, AI review and all three successful jobs in run 50439601358. Merged with expected head as c7cc3d23c4ab3b3729d81b7e8375be3f1cafdfd3. Created feature/m2-archive-replay.
- Implemented versioned bounded archive snapshots for six market tables, canonical JSON lines, byte and count limits, checksum, immutable no-overwrite publication, validation and deterministic replay by observed availability. Added gap reporting and delayed-backfill, ordering, malformed data and offline tests. No database migration, new dependency or execution code.
- Found an OKX planned refresh previously counted as an outage. Refresh now starts on an active stream within 30 seconds of expiry. Rejection or missed deadline still closes the worker session. Added positive and negative tests.
- Extended soak diagnostics with polling coverage, outage streaks, per-symbol archive round trips and quality checks. Launched separate developer baseline and candidate endurance runs in disposable SQLite databases. Final figures and CI recorded on the PR. Windows owner-host validation and raw order book history remain open.
- Local validation passed 113 backend tests, Ruff, mypy, frontend test and build. Added PostgreSQL archive replay and deterministic capture checks to CI. No live trading, simulated execution, account access, paid services or learning enabled.

## 2026-12-20 - AUD reference and historical completeness

- Revalidated approved PR #7 head 9dd1cb5cd8f74f1850afc4e3ca826753c37b057d, recorded review and three successful jobs of run 50532784516. Merged using the approved SHA as 39de3512f807cc7ae585650829b6ced36174c59e.
- Sparse USDT/AUD trades motivated a separate optional bid/ask feed. Preserved trade freshness limits and the trade-only operational gate. Added status provenance, sampled transition auditing, bounded SQL retention and dashboard labels. Fixed invalidation timing so socket closure cannot leave quotes active during the close handshake.
- Added strict leading, interior and trailing minute checks, observation spans, v1 and v2 replay and an audited missing-minute repair command. A temporary SQLite public BTCUSDT repair recovered 60 of 60 missing minutes. Offline tests cover invalid pages, no overwrite, idempotency and delayed availability.
- Local Python 3.12 passed Ruff, strict mypy, 131 tests and migration 0006 to 0007, schema comparison, rollback and re-upgrade. The existing FastAPI TestClient deprecation warning remains. Frontend unit test and production build passed. Extended PostgreSQL CI to replay distinct quote and trade events. Developer endurance evidence belongs on the PR. Owner Windows verification remains open. Execution and learning stay disabled.

### Operational follow-up

- Initial five-minute development probe recorded 150 polls and 100% indicative and trade-based AUD coverage. Archive verification passed but depth reached only 94%. BTCUSDT exhausted the verified region and correctly stopped publishing while it fetched a new snapshot.
- Added a bounded proactive snapshot refresh while the original book remains sequence-valid. Verify the replacement against buffered updates and switch at the same update ID. An actual sequence gap still invalidates the book. The refresh path never invents levels.
- Split endurance captures into balanced segments of up to five minutes to handle busy periods without raising limits. Verify each file, then evaluate IDs and candles across the entire observation window. Extended local tests to 137 passing, including stale and future snapshots, wrong-symbol rejection, timeouts and a gap crossing a segment boundary. CI run 50540079184 passed on the earlier revision. Recheck all jobs after this change.

## 2026-12-20 - Operational verification and sustained reliability

- Revalidated PR #8 review, head 9d8d9c5f2fc9a11c3cf0145477b64b4b0f5a3880 and all three original successful CI jobs in run 50540386487. Merged using the expected head as dd10d67a351a4218a8c7abd69ae256ff099550f7.
- PR #8 recorded high aggregate readiness but no primary outage. Added repeated isolated loss and recovery tests using real sampled observations, per-symbol venue readiness and explicit reasons for failed qualification. Hardened Kraken metadata expiry during slow requests.
- The initial developer run reconnected after a missing close between backfill and streaming. Added bounded single-minute repair with exact interval validation and retry-delay preservation. Started a second 30-minute run with this change. Record final endurance evidence on the operational PR.
- Added a Windows evidence runner and tests for changed checkouts, failed subprocesses, safety flags, coverage, segment boundaries and recovery timing. Windows subprocess behaviour is simulated locally. The owner PC is still required.
- Corrected a test fixture that changed a trade timestamp while reusing its ID, which the regression guard correctly rejected. Added the scripts package marker to resolve duplicate mypy module discovery. Ruff, mypy, 161 Python tests and the dashboard test and build passed locally. FastAPI TestClient still emits its deprecation warning.
- No schema migration, new dependency, broker access, execution, learning, risk change or paid service.

## 2026-12-20 Brisbane - Independent USDT/AUD trades

- Rechecked the recorded review, approved PR #9 commit 8d038c5e2485d855af9f157e65d16cceba19dfcf and all three original successful jobs in run 50553266336. Merged with the expected head as ebc340afc4ba3eb55c32f553e87a44f5d8d09411.
- Checked public provider responses and pair metadata. Selected Independent Reserve, BTC Markets and CoinJar Exchange. Excluded old AUDUSDT observations, unsupported markets and completed orders without stable venue trade IDs. Independent Reserve AUD, USD and SGD samples had distinct trade GUIDs.
- Exploratory timestamp analysis over ten hours ending 2026-12-20 00:06:55 UTC used 1,000 Kraken, 50 Independent Reserve, 100 BTC Markets and 100 CoinJar trade rows. At one-second intervals with a 300-second lookback, Kraken alone covered 93.61%, adding Independent Reserve and BTC Markets covered 95.09%, and all four covered 95.58%. The longest joint gap after expiry was 347 seconds. These optimistic estimates omit network delays, sampling and corroboration. They cannot establish operational acceptance.
- Added opt-in collection, metadata expiry, independent retry handling, conflict checks, source-specific history, v3 replay, audit transitions, dashboard labels and source-count verification. The preliminary run exposed a decimal rejection. Added bounded exact rendering of small JSON decimals and tests for oversized exponents. Added partial progress summaries for long developer checks.
- Verified SQLite migration from 0007 through 0008, schema comparison, downgrade and re-upgrade. Local Ruff, mypy, 182 backend tests, two frontend tests and production build passed. Existing TestClient deprecation warning remains. CI now exercises duplicate insertion and shared numeric IDs across venues on PostgreSQL.
- Record developer endurance results on the PR. Windows verification remains outstanding. All new collection defaults off. No broker, orders, learning, fee, capital or risk changes.

## 20 December 2026 (Brisbane) - PR #10 and M2 AUD detection

- Revalidated owner-approved 0d8f7289066cecceee856b6ee524e2d34f625034, review and original successful backend, frontend and Compose jobs in run 50557766266. Merged #10 as db8b5b94ba469a742908aee0910bdbd25e52eeff.
- The preceding 30-minute run recorded 90.18% trade-only availability. Retained the 95% requirement, 300-second trade age, 65-second receipt age, quote rules and disagreement checks. Added a public Kraken v2 trade subscription alongside REST and verified matching native IDs. Inspected the public OKX spot instrument and recent trades. Its newest observation was hours old during discovery. No liquidity assumption.
- Added first-receipt matching, freshness and conflict tests, source and transport diagnostics, dashboard timing, five-minute windows, Windows evidence reconciliation and PostgreSQL replay coverage for OKX. Same schema, dependencies and default-off configuration. No execution or learning.
- Local checks passed with 196 backend tests, two frontend tests, Ruff, mypy and production build. The existing FastAPI TestClient deprecation warning remains. Started a one-hour public Linux run with isolated reference loss drills. Record the final metrics on the pull request. The owner Windows check remains open.

## 20 December 2026 (Brisbane) - M2 endurance diagnostics

- Confirmed PR #10 merged at db8b5b94ba469a742908aee0910bdbd25e52eeff with the approved head and original three successful jobs. Left PR #11 unchanged. This follow-up depends on its reviewed tree.
- The earlier 40-minute partial checkpoint had 1,195 trade-backed polls including 57 CoinJar selections. The stream led REST for 32 matched IDs by a median 13.071 seconds. The interrupted run and subsequent missing temporary log cannot establish a completed hour.
- Additional direct trade checks returned invalid pair or missing product responses from Bitget, Luno, Gate, Bitstamp and Coinbase. Gemini returned no trades and Bybit was inaccessible. No new source qualified from those responses.
- Added optional, flushed local minute checkpoints and separate counts for transport health, trade freshness, backup selections and missing coverage. No credentials, migrations, fee changes, risk changes or execution. No change to the Windows acceptance decision.
- Ruff, strict mypy and 200 backend tests passed. The existing FastAPI TestClient warning remains. Record the new public developer run on the follow-up PR. Windows acceptance remains open.

## 20 December 2026 (Brisbane) - PR #11 merge and PR #12 verification

- Rechecked owner-approved a72deecf476d4fb1d5afd057d13a0ab73837c904 against db8b5b94ba469a742908aee0910bdbd25e52eeff, the recorded self-review and original successful run 50561503010. Merged as 407a32cddece5e0c3878a6477afe839f5e9b7494. Retargeted PR #12 to main.
- The first complete Linux run on 86c10e013a6db21de796e915d34bf31c92bfa222 passed with 1,742/1,790 trade-backed AUD polls, 24/24 reference drills and verified BTC and ETH replay. Two five-minute windows fell below 95%. No change to thresholds. Started a separate hour using the same collector. Keep results separate on #12.
- Enabled journaling in the Windows wrapper and independently reconciled AUD outcome, venue freshness, selection and observation totals. Verified the earlier complete report against the new reconciliation function. Local Ruff, strict mypy and 207 tests passed. Windows tests simulate the host and subprocesses. A real clean Windows run on merged main is still required.

## 20 December 2026 (Brisbane) - PR #12 merge and quote recovery

- Revalidated approved b33d3257a8d51351c08865d2c133d6dba2c4a049 against main 407a32cddece5e0c3878a6477afe839f5e9b7494 and the retargeted review. Original run 50610023151 retained successful frontend 156164045146, Compose 156164045335 and backend 156164045349. Merged as e738f35ad0515c0bd89de2404b27d2df0409d891.
- The previous second hour had trade coverage on 1,790/1,790 polls but only 1,312 fresh quote polls. Six stalls and 16 age failures were observed. An expired opening snapshot could force disconnection before a new update arrived. Added bounded waiting with no freshness credit, post-write checks, recovery diagnostics and provider retry date handling.
- Local Ruff, mypy, 219 backend tests, two frontend tests and production build passed. Existing TestClient deprecation warning remains. Test coverage includes expired snapshot recovery, malformed or repeated frames, deadline preservation, slow writes and isolated venue failures.
- Started a separate one-hour public-data test. Record results on the PR. Windows owner validation remains open. No capital, risk, threshold, account, dependency or execution change.

## 21 December 2026 (Brisbane) - PR #13 and independent quotes

- Confirmed owner-approved a36cad8e91cd0fbadf2b61cfaf525b976e5521b8, review and original successful jobs in run 50616814933. Merged #13 as 242a6803fa2ee86a0aefa533d67adf13a8e2b0c5.
- Inspected public snapshots. Independent Reserve returned explicit pair fields, UTC creation time, bids, offers and quantities. CoinJar lacked a timestamp in the sampled book response, BTC Markets returned a snapshot ID without an explicit book timestamp, and the sampled OKX spread exceeded the existing limit. Selected Independent Reserve with a separate default-off flag.
- Added source-specific replay, loss and recovery diagnostics, independent confirmation checks and a strict combined quote gate. No new dependency, schema migration, credentials, learning or execution. Local Ruff, mypy, 242 backend tests, two frontend tests and build passed. Existing TestClient warning remains. See PR for public endurance evidence. Windows validation remains open.

## 21 December 2026 (Brisbane) - M2 operational review

- Revalidated ac945fee840cac58d837b880b3aa4d9aa9947c80, review against 242a6803fa2ee86a0aefa533d67adf13a8e2b0c5 and the three original jobs in run 50712205065. Merged #14 as 6b1dbc5944cde4076ca763e4af81898a9c1f886e.
- Checked all 62 pinned packages individually by downloading hash-verified binary wheels targeting CPython 3.12 win_amd64, including the two Windows-only packages. The Linux download used an ephemeral marker-adjusted copy, without dependency resolution. No changes to the lock. This checks artifact availability only.
- Updated Windows instructions for an isolated checkout, reviewed remaining gates and added a read-only journal reviewer. It works on completed #14 reports. No changes to runtime, host acceptance criteria, data feeds, thresholds, learning or execution.
- Ruff, strict mypy and 255 tests passed. Existing FastAPI TestClient warning remains. Reviewed the first independent-quote journal and started another hour in a different time window. See PR for results. Leave owner validation open.

## 2026-12-21 (Brisbane) - M2 Windows acceptance

Merged #15 and #16 sequentially. Main CI passed after [#15](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/50767516173) and [#16](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/50768066447). The merged version passed 264 local backend tests. Rechecked the supplied owner report against the #16 merge SHA and evaluator. Sampling recovered from 808 to 900 observations. See the [acceptance matrix](milestones/M2_ACCEPTANCE.md) for coverage, limits and archive checks. The private journal was not supplied. Retain the failed run as historical evidence. No changes to execution, risk or learning settings.

## 2026-12-21 (Brisbane) - M2 closure and M3 offline simulation

PR #17 merged at 3640eb5be614222a6472835c6f32fc9a66f1edfe after checking the approved head and original CI run. The merged tree matched the reviewed content. All three [main jobs](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/50780386332) passed.

Started [M3](milestones/M3.md) with a disconnected AUD 50 replay and deterministic synthetic cost example. Verified the journal, exposure rejection, no double charge for spread, rounding remainder through partial and final disposal, timing, stale inputs and finite FX capacity. Ruff and strict mypy passed. All 285 backend tests passed including 21 new cases. Existing TestClient deprecation warning remains. No Windows replay, broker, paid service or real orders. No changes to M2 gates.

## 2026-12-21 (Brisbane) - M3 historical portfolio replay

- Rechecked the exact PR #18 head, review and original three job IDs. Merged at 38556e75910aa7b08e4dfcf4f9661218ade65108. The reviewed and merged trees match. [Main CI](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/50781770844) passed.
- Added the [historical replay CLI](milestones/M3.md), shared inventory accounting, atomic SQL checkpoint and journal, and deterministic resume and verify. Existing costs, safety limits and application execution flags remain unchanged.
- Local Ruff and strict mypy passed. All 310 backend tests passed with one existing dependency warning. The 25 new tests include delayed availability, duplicate shared FX, stale cross-symbol marks, injected rollback, restart, competing writers, changed inputs and damaged ledgers.
- Linux public-only smoke capture logged initial WebSocket timeouts and asynchronous InvalidStateError callbacks. Warmup and the subsequent 120-second smoke gate passed with 60/60 polls and both archives verified. This duration cannot pass operational acceptance. BTCUSDT contributed 1,682 events and ETHUSDT 946.
- Replayed four illustrative decisions against those archives. All four simulated fills completed with observed delays of 3,667 to 4,770 ms including depth sampling. Final cash AUD 49.91782201, zero inventory, realized AUD -0.08217799, modeled fees AUD 0.077642177900. Separate verify and resume processes returned byte-identical summaries. This exercise checks accounting only. Inputs were chosen using observed market conditions. No performance inference is warranted.
- No new Windows or PostgreSQL ledger run. No real orders, paid services or raw archives committed.

## 2026-12-21 (Brisbane) - M3 limit execution and valuation

PR #19 merged at 21d109a8025c8b97b805b71fd99dbf075861c361 after rechecking the approved commit, original job identities and review. All three [post-merge jobs](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/50784826906) passed. Verified the prior four-fill ledger unchanged.

The optional 250 ms depth setting produced 472 BTC and 464 ETH depth rows including warmup. Both median sample intervals were 300 ms. The 120-second Linux smoke run passed 60/60 polls and archive checks. Four illustrative simulated decisions used separately retrieved public Binance Spot filter metadata. Measured delays were 469, 369, 369 and 669 ms. The sample ended flat at AUD 49.92024166 including simulated fees of AUD 0.077567673620. Resume and verify matched. Different market windows preclude a controlled comparison or profitability conclusion.

Local Ruff, strict mypy and 332 backend tests passed, with one pre-existing TestClient warning. Added a PostgreSQL Compose check for interruption between checkpoint and journal insertion. The local rollback rehearsal used SQLite. No Windows run, broker access or changes to execution flags, learning, capital or safety thresholds.

## 2026-12-22 (Brisbane) - Offline stop and cost endurance

Merged #20 at ff20be011bd9c6c19b94748c55f992d01ab6b0d9 after checking the reviewed head and original CI jobs. The merged tree matched and [main CI](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/50881165047) passed.

Local Ruff, strict mypy and 344 backend tests passed with the existing TestClient warning. The first external stop command loaded too slowly to interrupt a 384-decision batch. Replaced the ORM startup path with a lightweight SQLite transaction sharing the stop record format. Three subsequent Linux process tests paused after 7, 9 and 13 decisions. After resume, emergency stop committed at 69, 61 and 64 respectively. The sealed ledgers verified. No hard latency guarantee or Windows result is claimed.

Accelerated 24-hour and 48-hour tests covered 3,456 synthetic decisions including rejections. At 48 hours, ending AUD balances were 33.53192192, 19.71321344 and 18.05196911 at 10, 20 and 50 bps per leg. The highest-cost case blocked 213 exposure increases and 213 short sales. All scenarios reconciled flat. These fixed-price costs are illustrative only. No changes to operating flags, initial capital or risk limits.

## 2026-12-22 (Brisbane) - M3 wall-clock qualification

PR #21 merged at ecf24178ef22c0a15a4ae920f47123e7398276bf after revalidating the exact reviewed head and original successful CI jobs. The reviewed tree matched main. All [post-merge checks](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/50914510043) passed.

Two overlapping Linux paced exercises each completed 180 fills over 30 real minutes. They paused after 61 entries, rolled back at transaction 121 and verified the full ledger on reconnect. Both reconciled flat with AUD 46.14029420 remaining and AUD 3.23875895400 fees. The final exercise verified all settlements independently. Elapsed time 1,800.131 seconds, CPU time 0.751 seconds, maximum scheduling lag 90.415 ms, peak resident memory 60,715,008 bytes, ledger size 413,696 bytes. The workload is synthetic. These are scheduling measurements, not venue latency or evidence of returns.

The [acceptance procedure](milestones/M3_ACCEPTANCE.md) records the concurrent public run, unresolved end gap and Windows preparation. Ruff, strict mypy and 351 backend tests passed with the known TestClient warning. Additional tests cover locked database recovery, a missed slot, altered financial records, worker failures and report flags. No Windows host run or application execution activation. Risk thresholds and capital unchanged.

A separate 120-second Linux follow-up failed the smoke gate. Both quote feeds were fresh at all 60 polls, yet 20 disagreement polls prevented use. The gap later closed. Archive checks passed. WebSocket callbacks also logged InvalidStateError during the run. Neither report identified which inputs conflicted. Added diagnostic extrema labels and a separate trade identity conflict label for future evidence. These are descriptive and cannot identify a faulty venue. No disagreement or freshness limits changed. The local environment disconnected before the diagnostic edit. Verification of that follow-up uses GitHub CI.

## 2026-12-22 (Brisbane) - M3 provider recovery

- Verified PR #22 head 75b294ad8c22658746b4d1c5230911d0ed74c34e and original green run 50921349185. Merged as e506c81330b01bdc8dad7633fb9b80489500d4be with identical tree. Main run 50964298245 failed the short refresh timing test and passed on retry without edits. Simulate the worker clock in that test to remove its narrow scheduling window.
- Reproduced a late HTTP CONNECT response after cancellation. Guard terminal callbacks and abort failed tunnels for all four public WebSocket adapters. Keep default certificate verification, proxy discovery and deadlines. Recheck the internal HTTPProxyConnection interface on websockets upgrades.
- Preserve AUD pricing gates and capture first spread evidence per conflict label. Earlier disagreements lacked individual prices. No provider was excluded. Windows workers retain private stderr and report callback failures.
- Ruff, strict mypy and 358 local tests passed with one Starlette deprecation warning. See M3_ACCEPTANCE.md for incomplete Linux evidence and remaining gates. No live or application paper execution enabled. Simulated starting capital remains AUD 50.

## 2026-12-22 (Brisbane) - M3 uninterrupted run and backup book eligibility

- Rechecked PR #23 at 8a3cb278fc89dadbe1db56dde7028efc20d96f6b and all three successful jobs in run 50967992801. Merged as 28501277f515f9b1eb72c28b8503d837a24daa80. No tree differences. Main run 50977853538 passed all three jobs.
- Concurrent Linux paper and public workers completed 30 minutes. Journal, archives, execution and recovery drills verified. See M3_ACCEPTANCE.md for totals and pending Windows verification.
- Investigated invalid backup spreads during the low-availability interval. Separate fresh advancing wide books from transport failures while retaining rejection, timestamp checks and rate-limit handling. Original adverse events lack raw bid/ask evidence to classify every failure. No spread, freshness, conversion, capital or execution setting changed.
- Local verification passed Ruff, strict mypy and 360 pytest tests. The synthetic recovery comparison is documented in M3_ACCEPTANCE.md.

## 2026-12-22 (Brisbane) - M3 Windows and backup recovery review

- Revalidated #24 at 5d10c6130df3b3f7bb999cad82ba97994a72ffef and original jobs in run 50982761378. Merged as 5b15aa626e5ed7d855ae3154f07287b354691b54. No file differences. All main jobs passed in run 51001996299.
- Validated the pre-change Windows report and assessed two interrupted Linux sessions separately. See M3_ACCEPTANCE.md for the 106-poll trade gap, observed CoinJar fallback and remaining owner checks. No raw owner files committed.
- Added selector regression coverage and included the permanent stop tests in the Windows procedure. Local Ruff, strict mypy, 361 tests and three accelerated cost scenarios passed. One existing Starlette deprecation warning. No changes to execution, risk, pricing, dependencies or capital.

## 2026-12-22 (Brisbane) - AUD conflict and independent source review

- Verified #25 head 3f433c738c2014d58a474ef236cadf4d9e026245 and unchanged successful jobs in run 51007159787. Merged as 0342fdc37315670de8b976663dff58e8a2b44659. Identical files. Main CI run 51012108181 passed.
- Completed concurrent Linux endurance. Ledger passed, AUD availability failed. Rechecked OKX trade 93640 against public history. See M3_ACCEPTANCE.md for the failed window and alternate venue findings.
- Added diagnostic age counts, a standalone CoinSpot timestamp probe and regression tests. Ruff and strict mypy passed, 375 pytest tests passed with one existing Starlette warning. The original probe ran before an explicit missing-timestamp type guard was added. No changes to accepted feeds, pricing, trading, risk, capital or dependencies.

## 2026-12-22 (Brisbane) - Liquidity diagnostics and owner verification

- Verified #26 reviewed head 1424b763d44f83e43cc352cb2b67a81dc52c2492 and original successful jobs in 51018172336. Merged identical files as a4f11e22c7eddde0104d52178dc2eb80de40cca7. Main run 51028529652 passed on retry after the early refresh timing test failed. Control only the test's worker clock and exercise the production refresh window and exact expiry.
- Recorded updated PR authority in CONTRIBUTING.md. Routine reviewed non-closing PRs may merge after successful checks. Milestone closure and material qualification or risk changes still require owner approval.
- Added standalone OKX liquidity observations and a fresh-checkout Windows launcher. Neither changes the application selector, capital, risk controls or execution flags. See M3_ACCEPTANCE.md for the probes, partial Linux evidence and separate recovery of both archives.
- Ruff, strict mypy and 387 tests passed locally with one existing Starlette warning. Windows launch is tested with mocks pending owner evidence. No external orders or private account calls.

## 2026-12-22 (Brisbane) - Windows owner review after #27

- Reassessed the supplied summary against the pinned #27 revision. Paper and controls passed. Market acceptance failed on trade coverage. See M3_ACCEPTANCE.md for the reconciled five-provider gap and limits.
- Added offline age and window checks. Ruff, strict mypy and 388 tests passed locally with the existing Starlette warning. No private report, runtime change, new provider or milestone closure.

## 2026-12-22 (Brisbane) - M3 liquidity observation

- Added optional public journal, isolated reader, archive replay and fault
  tests. Preserved application code, acceptance gates and execution settings.
- Recorded owner's profitability preference for reporting only. See M0 and
  M3_SHADOW.md for limitations, comparison results and remaining evidence.
- Ruff, mypy and 409 tests passed with one existing Starlette warning. Two
  archived windows, a simulated day of faults and 900 Linux public polls
  showed no additional coverage in market data. No Windows rerun or closure.

## 2026-12-23 (Brisbane) - M3 shadow fault audit

- Added isolated journal interventions and follow-up attribution with four
  tests. Ruff, mypy and 413 tests passed locally with one Starlette warning.
- See M3_SHADOW.md for the earlier capture audit, successful synthetic
  ledger run and interrupted public run. Reconstructed the patch through
  GitHub after the workspace disconnected. Require CI on the published head.
- No runtime, provider, risk, execution or capital changes. M3 remains open.

## 2026-12-23 (Brisbane) - Windows M3 acceptance evidence

- Reviewed supplied #30 owner summary against the pinned merge. All six
  checkpoint windows reconciled, paper and market assessments passed.
  See M3_ACCEPTANCE.md for numeric results and scope.
- Recovered the interrupted Linux journal through 1,079 of 1,800 scheduled
  polls. 1,046 aligned trades and 33 midpoint observations. No final record.
  Excluded from acceptance. No private journal or owner report committed.

## 2026-12-23 (Brisbane) - AUD profit reporting

- Replaced the daily percentage goal with the owner's weekly AUD comparison.
  Added a local replay exporter and dashboard views for actuals, scenarios,
  historical pace and goal. See M3_PROFIT.md for definitions and limits.
- Verified both export routes on the existing synthetic ledger. Ruff, mypy,
  416 backend tests (one existing Starlette warning), six frontend tests,
  production build and local Chromium interaction checks. No real strategy
  earnings evaluated or new runtime dependencies. M3 remains open.

## 2026-12-23 (Brisbane) - Sustained market review

- Completed one uninterrupted hour, independently confirmed both native
  trades behind a 131-poll veto, and recorded the failed interval in
  M3_ACCEPTANCE.md. The earlier separate Windows result remains valid.
- Added a regression for disagreement between two trades each individually
  close to Kraken. Ruff, mypy and 417 backend tests passed with the existing
  Starlette warning. No application or policy change, no milestone closure.

## 2026-12-23 (Brisbane) - Paired book diagnostics

- Isolated public BTC Markets and OKX observation, bounded local journals,
  deterministic review and exact depth/fee comparison. No app, dependency,
  credential, capital or execution changes. See M3_PAIRED_BOOKS.md.
- Completed two overlapping captures and checked all six timed crosses
  independently. Ruff, mypy and 428 backend tests passed locally with one
  existing Starlette warning. No qualifying fresh-trade dispute observed.

## 2026-12-23 (Brisbane) - Correlate paired depth and selector evidence

- Completed another 3,600-second Linux market run and a separate 120-attempt
  timed study. Recorded the market pass, six observer errors, 107 matches
  and absent veto overlap separately. See M3_ACCEPTANCE.md and M3_PAIRED_BOOKS.md.
- Added offline trade-identity checks, bounded size/fee comparisons and a
  regression for delayed REST reconfirmation. Ruff, mypy and 437 tests
  passed with one existing Starlette warning. No provider, risk, capital,
  execution, configuration or dependency changes. M3 open.

## 2026-12-23 (Brisbane) - Kraken REST timeout recovery

- Bound first read-timeout recovery after a successful fetch to the existing
  request cadence, honour HTTP date backoff, limit successful payloads and
  mark the worker stopped on cancellation. No new permissions or dependencies.
- Ruff, strict mypy and 444 local tests passed with one existing Starlette
  warning. Verified cancellation, rate limits, retry spacing, malformed
  responses and independent trade expiry. Public fault exercise and M3
  review are recorded in M3_ACCEPTANCE.md. Windows was not rerun.

## 2026-12-24 (Brisbane) - Archive cutoff at minute rollover

- A five-minute check failed on both final candles. Freeze the sample
  boundary while collectors are running. Allow up to ten seconds for
  arrivals after minute close, preserving the original start and every
  required minute. Log the actual additional time separately.
- Ruff, strict mypy and 447 tests passed with one existing Starlette
  warning. Reproduced the cutoff with SQLite and segmented replay across
  an hour. Confirmed delayed visibility, genuine missing minutes, clock
  jump rejection and no wait outside the boundary. M3 remains open.

## 2026-12-24 (Brisbane) - Kraken quote diagnostics and shutdown

- Track bounded failure categories and the last retry delay, clear state
  on shutdown during backoff, and distinguish unselected fresh quotes,
  stale quotes, sampled-out frames and reconnect gaps. No sampling change.
- Add offline shadow analysis, independent journal counter checks and
  Windows review flags. Replayed seven completed journals and rejected
  an interrupted one. See M3_ACCEPTANCE for the two one-hour intervals.
- Ruff, strict mypy and 455 tests passed on the staged backend in an
  isolated checkout. One existing Starlette warning. Windows not rerun.
  No changes to cost, schema, execution, provider selection or limits.
  M3 remains open.

## 2026-12-24 (Brisbane) - Isolated Kraken book comparison and endurance

- Added manual public-only paired capture and forward-only offline
  replay with checksum verification. Kept observation code outside
  the application. No price outputs, new dependencies or credentials.
- Examined 20 minutes and then a separate 30-minute capture. The
  last-arrival comparison improved same-venue price agreement without
  extending quote lifetime. See M3_KRAKEN_OBSERVATION for limitations.
- Recorded two separate uninterrupted Linux 30-minute market and paper
  runs, a 25-minute quote worker exercise and 48-hour accelerated cost
  scenarios in M3_ACCEPTANCE. No Windows rerun. No milestone closure.
- Ruff and strict mypy passed. 491 local tests passed with the existing
  Starlette warning. Replay rejected interrupted, corrupted, clock-skewed
  and unconfirmed inputs. No changes to provider selection or execution.

## 2026-12-24 (Brisbane) - Verify simultaneous quote failures

- Separate concurrent unavailability from rejected fresh quotes, including
  backup-only disagreements. Reconcile overlap counts in journal review
  while retaining older evidence. Add offline dual-worker tests and guard
  against attributing recovery across missing samples.
- Replayed eight completed observation journals. The interrupted journal
  failed review. Ruff, strict mypy and 494 tests passed with one existing
  Starlette warning. No new market run or Windows verification claimed.
  Provider qualification, execution, AUD 50 paper settings and risk limits
  remain unchanged. M3 stays open.

## 2026-12-24 (Brisbane) - First practice walkthrough

- Added a release requirement for a beginner guide with screenshots,
  a Windows walkthrough, and an example from a verified synthetic ledger.
  Corrected the status endpoint's milestone label to match the M3 page.
- Used the built dashboard with offline responses from a disposable test
  database. Exercised saved section choices, the weekly example, period
  switching, local file loading, clearing, history and an unavailable
  service. Verified all five lossless captures against the originals.
- Ruff, mypy, 494 backend tests, six dashboard tests and the production
  build passed. One existing Starlette deprecation warning. Windows guide
  setup has not been tested on the owner PC. M3 remains open. No changes
  to execution, learning, starting capital, pricing or risk controls.

## 2026-12-24 (Brisbane) - Windows evidence and sampling delays

- Rechecked the Windows owner summary pinned to PR #37. The aggregate
  pass includes three missed market slots. Recorded quote coverage, the
  weaker trade window, process metrics and evidence limitations in
  M3_ACCEPTANCE.md. No raw owner data committed.
- Added bounded timing diagnostics to the final market result. A fake
  clock exercises slow status reads, work overruns, delayed starts,
  terminal gaps, the diagnostic cap and the safety request order.
- Ruff and strict mypy passed. 503 backend tests passed with the existing
  Starlette deprecation warning. No new Windows or public-data run claimed.
  M3 remains open with unchanged safety and paper-only constraints.
- Additional simulation exposed an existing boundary error. A fractional
  clock origin could assign a poll to the preceding slot because elapsed
  seconds rounded down. Compare against absolute deadlines. After the fix
  3,000 simulated schedules (243,390 scheduled slots including artificial
  delays) preserved slot uniqueness, skip counts and identical scheduling
  with and without instrumentation. Four new boundary cases bring the
  full local suite to 507 passing tests. The Windows summary cannot
  attribute its three missed slots to this issue.

## 2026-12-24 (Brisbane) - Reduce avoidable work between market polls

- Scope the Kraken reference and AUD public clients separately to the
  enabled app lifespan. Disallow response cookies and redirects. Keep
  standalone client cleanup, public URLs, TLS verification, rate limits,
  provider eligibility, failure delays and request timeouts intact.
  Drain workers before closing transports, including worker failure.
- Validate each depth event as before. Sort levels only for actual
  consumers. Check age again before preparing a sample after a slow audit.
- Offline replay of 3,000 consecutive updates at 100 ms, 1,000 bid and
  ask levels each, 250 ms sampling, simulated storage. Sorted 1,000
  times instead of 3,000. Both produced 1,000 identical records. Linux
  process time in this single comparison was 1.280 vs 0.483 seconds.
  This does not measure total feed cost or prove the Windows cause.
- 519 backend tests passed, including public client cleanup and faults
  between samples. Ruff and strict mypy passed. Existing Starlette
  deprecation warning. The concurrent Linux run uses the earlier #40
  revision. New Windows timing evidence and M3 sign-off remain outstanding.

## 2026-12-24 (Brisbane) - Verify sampling reports and journal boundaries

- Rejected contradictory schedule totals, invalid durations and impossible
  gaps. Reconcile partial missed-slot counts with the final report. Require
  timing for the current Windows runner and retain compatible older evidence.
- A late final read previously could create a second entry for the duration
  boundary. Only the final record can own that boundary now. Earlier missing
  checkpoints remain errors.
- The earlier Windows report still passes historical review and cannot
  supply the missing phase evidence. Tests rejected edits to its cadence,
  duration and timing. Ruff, strict mypy and 561 backend tests passed,
  with one existing Starlette warning. No changes to market eligibility,
  risk controls, trading or learning. No new Windows run claimed.

## 2026-12-24 (Brisbane) - Isolate quote gaps from sampling effects

- Added offline attribution of Kraken gap sequences and recovery with
  unknown states for missing evidence. Extended paired replay to count
  size conflicts and compare the two-second receipt filter against the
  same unique ticker events without spacing. No new production path.
- Eight completed shadow journals reviewed. The interrupted capture
  remained ineligible. Historical ticker replay found four extra fresh
  observations in 1,500 checks. See M3_KRAKEN_OBSERVATION.md.
- Ruff, strict mypy and 580 backend tests passed. Existing Starlette
  warning. No change to execution, risk policy, thresholds or market
  qualification. M3 remains open.

## 2026-12-24 (Brisbane) - Make Windows owner progress visible

- Display elapsed minutes and pending work about every five minutes in
  the controller. No worker polling changes, additional network requests
  or reads of the active journal. Keep timeouts and exit codes unchanged.
- Explain collected vs scheduled observations, usable quotes, matching
  trades and recorded causes for review without guessing the root cause.
  Reports with failed checks do not receive a positive summary.
- Replayed the historical Windows totals and simulated waits. Ruff,
  strict mypy and 586 backend tests passed with one existing Starlette
  warning. Native Windows launch remains unverified for this revision.
  M3 remains open and paper-only.

## 2026-12-24 (Brisbane) - Align parallel Kraken observations

- Completed the #40 Linux run with all 900 slots observed. Replayed
  journal, paper ledger, simultaneous connection and isolated fault
  evidence. Independent Reserve covered 73 primary quote misses.
- Added a read-only same-host comparison with three time cutoffs. All
  three identified the same six retry and two stale observations. No
  price output, source promotion, execution or safety changes.
- Reviewed two clock edge cases. Exclude observations outside either
  capture end and separately classify reported fresh quotes that expired
  by receipt. The real overlap counts were unchanged after both fixes.
- Ruff and strict mypy passed. 598 backend tests passed with the existing
  Starlette warning. Windows sampling remains unverified for the new
  implementation. A separate run on #44 is tracked independently.

## 2026-12-24 (Brisbane) - Post-change operational review

- Repeated the 30-minute public-market and isolated AUD 50 exercise on
  Linux main after #44, without overlapping the previous market workers.
  Both intervals collected 900/900 scheduled observations. Independent
  Reserve covered all primary quote misses. Kraken reached 799/900
  on the second interval. No claim of improved primary availability.
- Checked final JSON against the journal, timing arithmetic, archive
  continuity, callback diagnostics and the ledger in read-only mode.
  Both worker exits were zero. The Windows assessment returned host.
- Updated milestone tracking and the changelog. M3 remains open pending
  Windows timing, sustained reliability and adverse-market evidence.
  No milestone closure, risk adjustment, order integration or learning.

## 2026-12-25 (Brisbane) - Windows sampling and offline evidence review

- Reconciled the owner's #46 Windows report against its pinned revision.
  All 900 samples and 180 simulated fills were recorded. Preserve the
  earlier three missed slots and the new weak final trade interval.
- Added a read-only summary checker with strict timing and existing market
  and paper checks. Verified the one-sample checkpoint offset, flags,
  disagreement vetoes, worker results and archive bounds and streams.
  Diagnostics cannot replay private files. No raw reports committed.
- Review exposed contradictory streams, disagreement counts and boolean
  accounting fields. Added regression cases before publication.
  Ruff, strict mypy and 638 backend tests passed, including 40 focused
  cases. Known Starlette test-client deprecation warning remains.
- M3 stays open. No execution, learning, qualification or safety changes.

## 2026-12-25 (Brisbane) - Explain Kraken comparison differences

- Replayed the #40 paired capture offline. All three observations unique
  to the active feed without a guard coincided with ambiguous probe
  timestamps. No active-only observation in this sample was vetoed.
  Retained the previous availability counts at all three cutoffs.
- Added exclusive reasons, timing asymmetry counts and a separate
  category for active events ahead of the read. Rechecked expiry,
  conflicting sizes and prices, clipped histories and veto accounting.
- Ruff, strict mypy and 645 backend tests passed, including seven new
  comparison cases. The existing Starlette warning remains. No application,
  database or provider changes. A separate one-hour test on #46 is ongoing.

## 2026-12-25 (Brisbane) - Diagnose simulated primary outages

- The first five-minute checkpoint of the separate #46 hour reported
  one failed ETHUSDT drill. Kept the run on its original code.
- Added a bounded snapshot of the first unavailable sample during each
  simulated loss, with separate service and drill qualification, signed
  ages, restore and recovery timing. Identify failed symbols at checkpoints.
  No prices, trade IDs, network errors, extra requests or policy changes.
- Compared the original and instrumented drills under 1,000 deterministic
  fault scenarios (seed 46), 16,140 samples. Every original report field
  matched. Both versions produced 28 passes and 972 failures, including
  878 exercises with at least one unavailable sample. The synthetic fault
  mix cannot estimate market reliability.
- Ruff and strict mypy passed. 649 backend tests passed with the existing
  Starlette warning. Four new cases cover independent agreements, missing
  and old observations, disagreements and checkpoint reporting.
  No new owner run requested. Older evidence has no first-loss snapshot.

## 2026-12-25 (Brisbane) - Stress historical dependence on one venue

- Added an offline quote exposure check for complete uninterrupted AUD
  shadow files. Reconciled window losses with a separate direct scan.
  Examined nine complete files and rejected a partial file. Preserved
  the prior adverse-market failure and kept short captures separate.
- In one 900-slot run, 41 losses over 85 slots would leave exactly 95%
  usable quotes. This would fail the strict gate. No observed outcome
  was revised. The experiment cannot predict counterparty behaviour.
- Ruff, strict mypy and 656 backend tests passed with the existing
  Starlette warning. Seven new cases cover interruption, vetoes, spacing,
  ties, strict arithmetic, inconsistent results and exhaustive short inputs.
  Offline only. No active qualification, risk or execution changes.

## 2026-12-25 (Brisbane) - Abrupt writer recovery

- Added a disposable SQLite test that exits three dedicated child
  processes at distinct transaction boundaries. Separate processes
  reopen and verify the saved work. No user ledger input or service
  calls. The test requires the expected exit code and committed prefix.
- Fast run recovered 60, 120 and 150 committed entries, then verified
  all 180 fills against the independent AUD 50 accounting exercise.
- Added a parent-process guard, bounded cleanup on interruption and
  separate JSON output. Ruff, strict mypy and 664 backend tests passed with the
  existing Starlette warning. The paced test is tracked separately.
  No host power loss or PostgreSQL process interruption was tested.

## 2026-12-25 (Brisbane) - Full-hour verification and recovery follow-up

- Reconciled the uninterrupted #46 Linux hour. The market worker exited
  1 and operational acceptance failed. All 1,800 slots and AUD quotes
  were available. One of 24 drills failed for ETHUSDT, with no fresh
  backup at four observations. The last trade gap remained open. Preserve
  the pass on the separate 900-slot Windows interval.
- Independently checked timing, journal totals, archive streams, service
  eligibility counts, drills and callbacks. Compared the simultaneous
  Kraken capture, sole-source dependence and liquidity interventions.
  No violations across 1,310 injected faults. Both Kraken connections
  lacked support at 233 of 1,791 overlapping observations at zero guard.
- Completed two isolated paced crash exercises, including the #51 harness.
  Both reconciled to the expected AUD 46.14029420. A separate deterministic
  clock experiment accounted for 1,364,400 scheduled slots across 1,000
  virtual runs. Added four timing regressions and an ETHUSDT scenario
  reproducing four lost fallback checks followed by normal recovery.
- Ruff, strict mypy and 669 backend tests passed. Existing Starlette
  warning remains. No new Windows run, active provider change, parameter
  relaxation, real order, credential use for trading or milestone closure.

## 2026-12-25 (Brisbane) - AUD replay integrity

- Preserved the first persisted receipt, bid, ask and both sizes when a
  Kraken or Independent Reserve quote reappears after restart. Reject
  conflicting contents under the same source, pair and millisecond.
  Recheck both age limits after storage. Same-millisecond sampling on
  an open Kraken connection keeps the first update as before.
- Check all Kraken AUD trade IDs in a REST or streaming batch. Reject
  contradictions in time or price even on older rows. Equivalent decimal
  formats are accepted. These are synthetic failure cases. No evidence
  attributes a previous market interruption to a collision.
- Ruff, strict mypy and 688 backend tests passed locally, including a
  disposable SQL replay and rollback check. Existing Starlette warning.
  The same probe runs in the isolated PostgreSQL schema in Compose CI.
  No selector changes, new venue, altered sampling or execution.

## 2026-12-25 (Brisbane) - Backup trade replay and restart

- PR #53 merged at c311d312264a2e1b9374128a714835e3edc978da.
  The reviewed tree matched main. All three checks passed on both.
- Reproduced false freshness with an 18-second OKX replay and a
  conflicting price after restart using synthetic ETHUSDT observations.
  An unchanged stream trade can no longer renew its own receipt, restart
  observation, consume a write slot or reset retry delay. A successful
  Kraken REST check can still reconfirm a trade without moving its event.
- Reject contradictory identities within batches and retained rows.
  Compare the first event with the newest stored ID and time by source
  and pair before pruning. A sampled cache cannot verify an unsaved or
  evicted event. This does not establish a cause for the #46 lost drill.
- Ruff, strict mypy and 703 backend tests passed locally. Existing
  Starlette warning. Exercised SQLite restart rollback and extended
  the disposable Compose PostgreSQL probe. No new trading functionality,
  fallback rules, threshold adjustments or changes to the one-second
  sampled write interval. M3 remains open.

## 2026-12-25 (Brisbane) - Connection reuse at normal polling rates

- Compared three local HTTP/1.1 requests per client at 5.1 and 30.1
  seconds between responses and the next request. On HTTPX 0.29.0 the
  default clients used three sockets each. A bounded pool used one each.
- On the existing scoped Kraken REST and Independent Reserve book clients,
  cap concurrent connections at four, idle connections at two and idle time
  at 45 seconds. Leave TLS, endpoint scope, timeout, cookies, backoff,
  polling rates, error handling and data qualification unchanged.
- A second loopback test with each configuration reused the socket, handled
  server closure, propagated a forced mid-request disconnect and recovered
  at the following request. This cannot demonstrate public server support
  for reuse or establish the cause of any previous read timeout. No
  additional automatic retry. No change to Kraken WebSocket behaviour.
- Ruff, strict mypy and 705 local tests passed with the existing Starlette
  warning. Added deterministic checks for dropped connections and the
  5, 10 and 5 second backup polling delays through failure and recovery.

## 2026-12-25 (Brisbane) - Kraken storage timing replay

- Rechecked #54 and #55 after merge at 85b03c89fd0a6153be8e08e35a3bda4dce2b787d
  and 1057545b2d12deb564b5b044807eb6af820635a9. Both matched the reviewed
  trees and passed all three jobs on their heads and main.
- Added offline comparison at four clock offsets using two historical
  probe pairs with 600 and 1,791 overlapping observations respectively.
  Separated age, timestamp conflicts, support, losses and vetoes. The
  highest match count depends on the recording. No evidence of improved
  active availability. No implementation or qualification change in the app.
- Checked the older hour against separate indexed lookup. Tested timing
  ties on both clocks, expired and future inputs, conflicts, wide prices,
  missing slots, vetoes and truncated files. Ruff, strict mypy and 726
  backend tests passed. Existing Starlette warning. No new Windows test.

## 2026-12-25 (Brisbane) - Windows result explanations

- PR #56 merged at e3b936b28ad217e6c9fa74e8ccc8ca7eb9d44025 with matching
  tree and three successful checks before and after merge.
- Explain allowlisted Windows failure groups and review flags. Keep
  failed reports free of unverified totals, unknown values and paths in
  the new explanatory lines. Separate an uncollected observation from
  a check with no usable quote or corroborated trade. Preserve report
  contents, return status, worker timing and all thresholds.
- Added a Windows results section to the illustrated practice guide.
  Ruff, strict mypy and 729 local tests passed with the existing Starlette
  warning. Synthetic message checks do not constitute a new Windows run.

## 2026-12-25 (Brisbane) - Reconcile backup drill evidence

- Added a standalone reader for owner summaries and raw market reports.
  Separate service counts from simulated decisions and recompute the
  outcome from fallback observations, failures and recovery. Reject
  impossible totals, unknown categories, contradictory times and
  incomplete first-loss records. The reader cannot grant acceptance.
- Rechecked four completed 30-minute reports and the failed #46 hour.
  The older hour retained the failed ETHUSDT exercise. A separate
  seeded test drove the existing drill generator over 120 synthetic
  schedules with 161,478 observations, 4,122 skipped times and 900
  failed exercises in 1,104 periods. Recomputed results agreed.
- Ruff, strict mypy for app and scripts, and 776 backend tests passed
  locally with the existing Starlette warning. No changes to market
  observation, settings, execution or Windows status codes.

## 2026-12-25 (Brisbane) - Additional public trade observations

- Confirmed #57 and #58 on main at 7ed6c2afcfb80bc62d1f1a393855d4fbaff13565
  and 4b407a4fa252aa271f018acfac932e5df94cc7f4. Reviewed trees matched
  and all three jobs passed on both pull requests and merges.
- Added optional public-only comparison of Gate, Binance and OKX
  BTCUSDT and ETHUSDT trades. No active registration or qualification.
  A pilot HTTP read timeout during metadata revalidation left 605
  observations. Verified rejection of the incomplete file. Preserve
  this failure separately. The cause and venue were not established.
- Version 2 tightens capture ordering, receipt timing and completeness.
  Replayed disconnects, delayed sources, expired data, an interrupted
  metadata refresh, backward clocks and missing observations in tests.
  No journals committed. Ruff, strict mypy and 813 tests passed locally
  with the existing Starlette warning. Independent execution liquidity
  and operational availability remain unverified.

## 2026-12-25 (Brisbane) - Agile project management

- Opened a sprint board with four ordered acceptance outcomes. Recorded
  engineering, project manager and owner responsibilities, the initial
  one-week planning window and the review process. The project manager
  works in development sessions. No scheduled activity, paid tool or
  change in approval authority.
- Keep new experiments separate from acceptance. Prioritise the baseline
  and corrected Linux evidence, adverse conditions, a current Windows
  check and a recommendation to the owner. M3 remains open.
- Verified local document destinations and the two referenced acceptance
  headings. Documentation only. No worker, risk or policy changes.

## 2026-12-25 (Brisbane) - Reconnection and sprint review

- #59 and #60 landed at 47b6c920a626333e629298c5090190784ee2ec4a
  and f5483bdb99ca219a50903000dc5d4fefa2a0c0bf. Rechecked the reviewed
  trees and backend, frontend and Compose jobs on both merges.
- The #52 Linux hour stopped with 1,381 observations at the last
  checkpoint. A network policy interruption left incomplete journals.
  Confirmed rejection of both market and Kraken evidence. Preserved
  partial files. The queued #55 worker had never started.
- Rechecked private repository access and the public Kraken clock and
  independent book. Started a new paired test on the #60 revision.
  Bound the subsequent hour to fresh output, completed predecessor
  checks and a time limit. No claim of endurance or Windows acceptance.
- Reviewed the priorities with the project manager. A single current
  Windows check remains part of owner verification. Keep the extended
  Linux evidence separate. Updated the board and recorded SQLite replay
  results for the three earlier journals. Documentation only.

## 25 December 2026 - M3 Windows backup exercise review

- Reproduced a false pass with contradictory recovery timestamps. The
  runner and offline reviewer now check the same market record for
  complete drill evidence, shared outage timing, possible fallback
  counts and conflicting first-loss data. Retain a diagnostic report
  when fallback counts are malformed. Keep the original market, paper
  and risk thresholds. No change to the feeds or selection policy.
- The current Windows command checks the copied summary locally. The
  archived #46 owner summary remains consistent with 900 observations
  and lacks the newer detail. The separate #46 Linux hour still fails
  its first ETH exercise with four unavailable samples. Neither is
  current Windows evidence.
- Local Python 3.12 checks passed Ruff, mypy and 827 tests with one
  upstream test-client warning. Reconciled 120 generated schedules
  with 161,478 observations, 4,122 omitted slots and 900 failed
  exercises. Failures remained visible. Windows execution is pending.

## 25 December 2026 - M3 overlapping quote gaps

- #62 merged at a2a18c6b6702478cc20e3084dc3c7a3ea043189e. The merge
  matched the reviewed tree. Backend, frontend and Compose passed again.
- Added offline counts for a simultaneous absence of fresh AUD quotes.
  Separate stale Kraken quotes from retry states, non-advancing backup
  timestamps from read timeouts, and the age of a retained price from
  permission to use it. Mask unexpected errors. The report has no
  effect on live feeds, eligibility, sampling, risk or simulated capital.
- Rechecked three completed historical journals, including four timeouts
  during simultaneous misses in 1798072642740773442. Two interrupted
  journals still failed review. A contradiction found during review now
  fails validation when an observing backup has a recent saved price
  but claims it is unavailable. A retry remains a valid exclusion.
- Python 3.12, Ruff, mypy and 833 tests passed locally with one upstream
  warning. No Windows run or milestone closure in this change.

## 25 December 2026 - M3 owner evidence and extended retry

- Verified the #63 merge on main at 3a102b780b499ffad7263e9c8ec35cd6adeb41f3.
  Reviewed the Windows summary against this revision. Passed, no rerun
  required. Recorded paired #61 and separate crash recovery results.
- Eight offline regression cases exercise a retained but unusable
  book during a Kraken stall. Python 3.12, Ruff, mypy and 841 tests
  passed locally with one upstream test-client warning. No active
  feed, broker, threshold or learning changes.
- The first extended #61 attempt ended after its minute 39 checkpoint.
  Verified public metadata and started a clean, separately monitored
  hour. Completion remains unverified. The project manager updated the
  sprint and held the milestone open for review and owner approval.

## 25 December 2026 - M3 provider exposure review

- Reviewed #64 at 59af865ff1b22fd47a28995a0974ea8ad3cd9a76 and merged
  at dbbedf39a1871ea4465578a275ad8855e54440a0 after all three PR checks
  passed. Confirmed the merged tree matched the reviewed head.
- Verified the second interrupted hour has no final report. The market
  reader and quote gap reviewer rejected both partial files. Preserve
  the 31-observation checkpoint separately from the 42 shadow samples.
- The project manager identified the workspace network restriction as
  the blocker. Recorded a comparison of three independent intervals
  and a developer procedure. No active provider or trading changes.

## 25 December 2026 - Portable developer hour

- Reviewed #65 at 836eba5752352d2c4be82a655f3a527282359bd1. Verified
  the merge at 31c4093acb577e4f33dc137fc48174ffdfa13a84 and successful
  backend, frontend and Compose checks before and after merging.
- A short check validated the BTC Markets instrument and public trade
  responses. Prior workspace interruptions remain unresolved for a
  sustained hour. No network policy or retry setting was changed.
- Added a pinned development runner and private journal review. The
  runner refuses a reused directory. It checks the standard BTC Markets
  paths before invoking the unchanged collector with every provider.
  The validation covers schedules, timing, both archives, simulated
  outages, source counts, callback errors and fault checks.
- Ruff, mypy and 864 local tests passed with one upstream warning.
  Reran all 23 new tests after final reconciliation edits. The
  synthetic hour exercises validation only. The separate public hour
  remains outstanding. No Windows owner acceptance rerun required.

## 25 December 2026 - Developer hour exposure review

- Verified [#66](https://github.com/ChrisTheITstudent/AutoTrader/pull/66)
  at 01a8ce300ec9da1cfafb9e2830bcafc1aaaeac0c and main at
  46eaf2b6a11ba428054d6e87563e663fa1186881. Backend, frontend and
  Compose jobs passed on both revisions. Verified the recorded review.
- The earlier task did not start a collector. Started one separate
  [diagnostic attempt](milestones/M3_ACCEPTANCE.md#developer-hour-checkpoint-after-pr-66)
  from a verified export. Its evidence is pending. No new scheduling.
- Added bounded, aggregate-only exposure reporting and read-only
  reconciliation of completed portable results, including #66.
  Replayed individual diagnostic components against the earlier
  #46 and #61 evidence without awarding a new pass.
- Corrected an initial test expectation for exactly spaced synthetic
  samples. Ruff, strict mypy and 869 backend tests passed locally with
  one existing TestClient warning. No local frontend or Compose rerun.
  Collection, providers, qualification, capital and execution controls
  are unchanged. M3 remains open.

## 25 December 2026 - Interrupted developer hour

- Verified [#67](https://github.com/ChrisTheITstudent/AutoTrader/pull/67)
  at cabf0fbf9a03baf8b7c05100bd3aa437d837c904 and the merged tree at
  03440db2eaa963e96e279d0b929f9e007c1ca219. All three checks passed
  before and after merge.
- [The #66 diagnostic stopped](milestones/M3_ACCEPTANCE.md#interrupted-diagnostic-on-pr-66)
  after the workspace denied a CoinJar request. Rechecked the source
  manifest and both incomplete journals. Kept raw evidence local.
- The project manager flagged the need to separate checkpoints from
  later observations. Added a read-only interruption check. Replayed
  all three separate attempts, each returning incomplete. No new
  collector launch, retries, network changes or acceptance credit.
- Added CoinJar product and trade checks to the developer startup
  test alongside BTC Markets. Tested all four requests with simulated
  connection failures, timeouts and invalid responses. Kept the same
  time budget, settings and collector.
- Local Ruff, strict mypy and 895 backend tests passed with one
  existing TestClient warning. Frontend and Compose are covered by CI.
  A complete hour on a host with sustained access remains outstanding.

## 25 December 2026 - Prepare the Windows developer hour review

- Verified [#68](https://github.com/ChrisTheITstudent/AutoTrader/pull/68)
  at cb1dd91bff5f40df0919bc47e8ee9e3817647c16 and main at
  00f22b079aaf80feaa132c6dd96468a8271919e1. Backend, frontend
  and Compose passed on the PR and main. The owner console confirmed
  startup only. No result is assumed. Keep Windows #63 separate.
- Rechecked the earlier 180-entry synthetic cost ledger in read-only
  mode. AUD 50 less AUD 3.85970580 in realised losses reconciled to
  AUD 46.14029420 with no holdings. The 24 replay and reporting tests
  and four dashboard profit tests passed. No projection was available.
- Prepared an [offline summary check](milestones/M3_DEVELOPER_HOUR.md#check-a-shared-summary).
  Review identified contradictions involving archive sizes, support
  for fault testing and impossible gap lengths. Added regression cases.
  The summary cannot authenticate or replace private records.
- Ruff, strict mypy and 901 backend tests passed with the existing
  TestClient warning. Another 250 synthetic window combinations
  reconciled offline. No new collector or local Compose run.
- The project manager documented outstanding decisions for the M4
  handover on the sprint board. M3 stays open. No change to active
  controls, simulated capital, learning or execution.

## 25 December 2026 - Windows hour and M3 decision

- Verified [#69](https://github.com/ChrisTheITstudent/AutoTrader/pull/69)
  at 1bab55b7aa8f42c6db41238feae988b1d2d73b8e and the integrated tree
  at afd314e16d28e2b462f03e37bd253cc1b6c1325b. Backend, frontend and
  Compose passed on the pull request and main.
- Checked the owner's [separate #68 market hour](milestones/M3_ACCEPTANCE.md#windows-developer-hour-on-pr-68)
  against 00f22b079aaf80feaa132c6dd96468a8271919e1 using the #69
  offline reviewer. The reported success was consistent. The private
  Windows files remain on the owner host. No additional collector ran.
- Reconciled all 12 periods, quote and trade thresholds, backup
  eligibility and 24 drills. Preserved earlier failures and #63.
  Checked twelve additional synthetic loss and recovery cases across
  BTC and ETH. All behaved as expected. Keep the OKX dependency visible.
- Local Ruff and strict mypy passed. Fifteen tests initially failed
  because the workspace proxy needed SOCKS support. With socksio 1.0.0
  isolated outside the project, 901 tests passed with the existing
  TestClient warning. No dependency changes. Frontend and Compose
  checks are delegated to GitHub CI.
- Engineering and the project manager recommend offline M3 acceptance.
  Chris retains the decision on the reviewed pull request. No trading,
  learning, capital, cost, qualification or safety changes. M4 design
  decisions remain open.

## 26 December 2026 - Close M3 and start M4 design review

- Matched [PR #70](https://github.com/ChrisTheITstudent/AutoTrader/pull/70)
  to Chris's approval of 316a3b346eab9ed89a96778d8c8239691ef59cf0 on
  afd314e16d28e2b462f03e37bd253cc1b6c1325b. Rechecked the AI review
  and original three successful jobs, then merged with the expected
  head. [Main](https://github.com/ChrisTheITstudent/AutoTrader/commit/e1705bfc326d0b8e8e42c1c56196d294268be972)
  had the expected parents and identical files. All three [main jobs](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51808559958)
  passed. M3 closed for offline simulation only.
- The project manager updated the [sprint priorities](milestones/SPRINT.md).
  Engineering mapped current guards, missing inputs and restart behaviour
  to [six proposed decisions](milestones/M4.md). Keep adverse evidence
  and single-source dependence in the next review.
- Added five regression cases against existing code. Confirmed that
  both fees count before a partial purchase, remaining cash can bind
  below AUD 25 after a realised loss, and a cheaper mark cannot release
  the other symbol's acquisition cost. Rechecked restart consistency.
- Local Ruff, strict mypy and 906 backend tests passed with the existing
  TestClient warning. Local test proxy support stayed outside the project.
  Frontend and Compose verification use CI. No new collector, order path,
  application change or policy implementation. Chris decides D1 through D6.

## 26 December 2026 - First M4 offline implementation

- Verified [PR #71](https://github.com/ChrisTheITstudent/AutoTrader/pull/71)
  and its integrated tree on main at `5a17cf726dd41aaeef4e1683c3a9b273675f2025`.
  Chris approved D1 through D6 for offline simulation only. The project
  manager updated the [sprint board](milestones/SPRINT.md) and retained
  the separate owner gate for closing M4.
- Added an independent replay with one AUD 50 account, reservations,
  stressed exit checks across both holdings, Brisbane daily suspension,
  peak loss and permanent stops. Each transaction records the inputs,
  decision, reasons and resulting state. No existing replay format,
  service switch, provider policy, trading or learning path changed.
- Review caught two timing defects. A missing ETH reference must not
  conceal a verified BTC peak or loss. A cancellation between execution
  and receipt cannot release money already committed to an earlier fill.
  Added [regressions](../backend/tests/test_risk_edges.py). Midnight
  also needs recorded eligibility through the boundary.
- Local Ruff, strict mypy and 1,032 backend tests passed, including
  126 new risk tests. The existing TestClient deprecation warning
  remains. The [offline example](milestones/M4.md#try-the-offline-example)
  verified AUD 49.95711438 after costs. A separate interrupted partial
  purchase and sale recovered exactly AUD 49.95354058 in SQLite.
  Frontend, dependency audits and disposable PostgreSQL use GitHub CI.
- Outstanding work includes independent capture of provider decisions,
  comparing historical vetoes and outages, and longer recovery tests
  across Brisbane days. No new collector, external service or expense.
  M4 remains open. No live execution, real funds or autonomous learning.

## 26 December 2026 - M4 provider evidence and recovery across midnight

- Confirmed the [#72 integration record](https://github.com/ChrisTheITstudent/AutoTrader/pull/72#issuecomment-8074121206)
  against main at `9b901cfd104081227334d203e266e1a061f39bee`. Its tree
  matched the tested checkout. Backend, frontend and Compose passed on
  both revisions. The project manager updated the [sprint board](milestones/SPRINT.md).
- Added a bounded [recorder](../backend/app/risk/recording.py) for the
  decisions of the existing provider policies at one simulation instant.
  Check selected primary trades, depth, conversion quantities and times
  against the archives before replay. Preserve the original observation
  format for #72 and pin the new format separately. No new service,
  network call, provider policy, workflow or runtime switch.
- Review identified a valuation issue when only an unowned instrument
  lost its candle. Check both instruments for admission and keep verified
  loss and peak checks for held assets. A test also reused a trade ID for
  two different trades. Corrected the fixture and kept the conflict guard.
- Local Ruff and strict mypy passed. All 1,071 backend tests passed with
  the existing TestClient deprecation warning. The 38 new recording cases
  use synthetic inputs. The round trip reproduced AUD 49.95711438. A new
  SQLite test retained a daily suspension through restart, verified the
  Brisbane midnight reset, preserved the AUD 59.83073747 peak and stopped
  permanently at AUD 53.54752278 with the unsold 0.06 units intact.
  The same case runs on disposable PostgreSQL in CI. CI also covers
  frontend and dependency audits.
- No owner-host run, historical data collection or real-market reliability
  claim. Repeated receipts and differing quote selections can prevent a
  replay. Evidence at one instant cannot establish a continuous midnight
  boundary. Matched historical decisions and extended recovery remain
  open. AUD 50 simulated, no live orders, no real funds and no learning.

## 26 December 2026 - M4 offline comparison and competing stops

- Confirmed the [#73 merge and checks](milestones/SPRINT.md#verified-in-pr-73).
  The tested source matched all root entries on main at
  `572b3c72565112765fbdd0e328b216c4285630b0`. The project manager
  identified M4-04 as the next priority and M4-05 as independent work.
- Rechecked the supplied [#68 aggregate](milestones/M3_ACCEPTANCE.md#windows-developer-hour-on-pr-68).
  The M3 checker returned `consistent_claim`. The M4 recording reader
  rejected the same summary. The earlier run lacks simultaneous order
  and provider evidence. Matched historical replay remains open.
- Added an [offline comparison](milestones/M4.md#compare-saved-evidence-offline)
  and [tests](../backend/tests/test_review_risk_recording.py). Share the
  replay clock and per-sample checks. Report a different receipt, a
  conflicting venue and a missing sample separately. Review found that
  a mismatched receipt could hide a veto in the report and that argument
  errors could repeat a private path. Corrected both and added tests.
- Replayed 1,800 synthetic observations at two-second intervals from
  [the fixture](../backend/tests/provider_rig.py), starting at its T.
  Disconnected the AUD quote on zero-based samples 85, 185 and every
  100 thereafter. The comparison matched 1,800 instants and counted
  18 missing quotes. Every tenth sample starting at zero requested
  0.06 units, cycling BTC buy, ETH buy, BTC sell, ETH sell. Used the
  demo rules and fill-or-kill limits of 100 for buys and 99.99 for sales.
  Paused the #73 code at entry 161 with AUD 9.01800900 reserved. After
  resume on the new code every journal record and state matched an
  uninterrupted #73 run. Both verified 38 fills, 71 projected daily
  loss refusals and 71 refused sales without inventory. Both finished at
  AUD 49.18517322 with no holdings. The test measures costs and recovery.
- The [recorded outage cases](../backend/tests/test_risk_recorded_outages.py)
  refused the pending purchase and five retries after primary and OKX
  loss, with and without eligible Kraken. Checked both symbols at trade
  receipt expiry and the five-second recovery boundary. No refusal cost.
- The [stop probes](../backend/tests/paper_sql_probe.py) each passed
  30 additional SQLite trials. Two simultaneous stops preserved a
  reservation and blocked the fill. Losing the partial fill reply, rolling
  back a stop and then losing the committed stop reply preserved exactly
  one purchase, 0.065 units, AUD 40.23049025 cash and one permanent seal.
- Local Ruff, strict mypy and 1,105 backend tests passed. The initial
  run lacked the local SOCKS client support used by 15 mocked tests.
  Reused the existing test environment and retained the TestClient
  deprecation warning. Frontend, dependency audits and disposable
  PostgreSQL use CI. No change to providers, dependencies, service
  settings, AUD 50 simulated capital, fees, risk thresholds or live gates.
  No collection, real funds or autonomous learning. M4 remains open.

## 26 December 2026 - M4 private evidence retention and replay

- Chris explicitly approved [#74](https://github.com/ChrisTheITstudent/AutoTrader/pull/74)
  at `4c8ee8f1f14d7a24cc11781d49889b8e6cc955de`. Rechecked the base,
  reviewed commit and three successful jobs immediately before merge.
  [Main verification](milestones/SPRINT.md#verified-in-pr-74) matched
  all 219 files and confirmed the PostgreSQL stop checks.
- The project manager prioritised preserving the inputs missing from
  the earlier Windows hour. The [offline helper](milestones/M4.md#preserve-a-recording-with-its-two-market-archives)
  saves the original bytes and publishes a manifest last. Reopen checks
  the retained digest, file inventory, original segment order, full-file
  sizes and digests, market intervals and recorded decisions. A valid
  comparison with differences remains available for investigation.
- Review caught two opportunities for an archive to change between
  reading and reporting. Added a final bounded readback on both paths
  and [tests](../backend/tests/test_risk_evidence.py) for interrupted
  writes, changed bytes, invalid metadata, private diagnostics, conflicting
  writers and a missing market. The helper assumes private local storage
  and a separately retained digest. It cannot authenticate the producer.
- Reopened the earlier 1,800-sample synthetic recording in a separate
  process. The three original files totalled 9,292,820 bytes. Retained
  all 18 quote outages. Replaying 180 planned orders in a fresh SQLite
  database reproduced the earlier sequence of 1,800 records and account
  states, verified AUD 49.18517322 and left no holdings.
- [Saved-input tests](../backend/tests/test_risk_saved_replay.py) retained
  both positions after an interrupted reservation, denied a request one
  millisecond after its evidence, preserved a suspension around Brisbane
  midnight and retained the peak across a missing BTC valuation. A
  competing operator stop preserved the reservation and refused resume.
- [Shared conversion and partial fills](../backend/tests/test_risk_saved_costs.py)
  used synthetic venue rules. Cancellation took effect before the fill
  at 299 ms and lost the race at 300 ms. After the BTC fill, quote
  capacity of 12.01199999 USDT blocked ETH. Exactly 12.01200000 covered
  both purchases including fees. A possible exit worth 4.9999849 USDT
  failed the five USDT minimum. With one more lot as the minimum, all
  three quantities passed both assessments. The simulator reserved
  AUD 7.59616959, filled 0.05052 BTC and cancelled the remaining 0.00002.
  Verified cash was AUD 42.40683642.
- Local Ruff and strict mypy passed across the backend and 92 typed
  source files respectively. All 60 new tests passed in isolation and
  all 1,165 backend tests passed together with the existing TestClient
  deprecation warning. New saved replay cases ran on SQLite. Windows
  and disposable PostgreSQL were unavailable locally. The existing
  PostgreSQL checks run in CI. Matched historical inputs remain missing.
- M4 stays open. No collector, raw evidence in Git, service change,
  provider change, order routing, learning, costs or migrations. The
  simulator retains AUD 50 starting capital and all approved limits.

## 26 December 2026 - M4 recovery of saved decisions on both databases

- [PR #75 integrated](milestones/SPRINT.md#verified-in-pr-75). A local
  SQLite process exited while inserting the first fill after entry 161.
  Fresh processes reopened the original synthetic inputs, resumed and
  verified all 1,800 records and account states against the earlier run.
- The [saved recovery probe](../backend/tests/saved_risk_probe.py) closes
  its synthetic source and reopens four saved archive segments and one
  recording for each attempt. It compares each committed prefix with
  an uninterrupted SQLite run. Nine faults include rollback before
  commit and lost replies after commit. A separate manual stop protects
  the first holding and the pending second purchase.
- On SQLite, both fills left AUD 31.96398200 cash and 0.06 units each
  of BTC and ETH. Fees totalled AUD 0.036018. A daily suspension
  survived the missing Brisbane boundary evidence. The AUD 60.68545394
  peak survived a pricing gap. The next valuation at AUD 49.91422876
  triggered the permanent stop. All 12 rows matched. A separate stop
  after a rolled-back ETH fill retained BTC and reserved AUD 9.01800900.
- Local Ruff, strict mypy, the workflow syntax check and all 1,166 backend
  tests passed with the existing TestClient warning. Windows, Docker
  and PostgreSQL were unavailable locally. Require the Compose job to
  confirm the matching PostgreSQL rows and checkpoints in fresh schemas.
  The test runs in an ephemeral container with read-only test and script
  mounts. All previous CI steps, permissions and cleanup remain intact.
- This evidence is synthetic. No capture, raw evidence in Git, change
  to services, subscriptions, provider decisions, simulated capital,
  risk limits, learning or execution settings. M4 remains open.

## 26 December 2026 - M4 historical evidence checks

- [Verified #76](milestones/SPRINT.md#verified-in-pr-76) on main. The
  project manager retained M4-04 as the priority. Rechecked the earlier
  1,800-poll Windows summary against its M3 revision. It passes that
  summary review and fails the M4 recording reader. No paired historical
  originals were available for this review. The owner machine is untested.
- [Local discovery](milestones/M4.md#find-possible-recordings-on-windows)
  reported one candidate in the development checkout. It examines only
  filenames and metadata. The separately retained manifest digest
  identified the known synthetic fixture when verified. Its 1,800
  samples retained 18 unusable quotes. A plan derived from the original
  synthetic ledger for testing matched all 180 request times. Asking for
  historical evidence returned a source mismatch. No historical claim.
- [Plan checks](../backend/tests/test_risk_plan_review.py) covered an
  order between updates, non-overlapping window boundaries, conflicting
  receipts, missing archive samples, unknown orders, vetoes, source and
  revision mismatch, malformed plans, changed inputs and private output.
- [Contradictory inputs](../backend/tests/test_risk_contradictions.py)
  exposed false matches. A selected reference could carry a disagreement
  reason. Individually valid AUD records could contradict the existing
  trade and quote rules. Midpoint and quote availability could also
  disagree. Reconciliation now rejects these before touching the ledger.
  Exact threshold cases and actual recorded refusals remain intact.
- Local Ruff, strict mypy on 93 source files, 1,211 tests and changed
  documentation links passed. The existing TestClient warning remains.
  Verified standalone discovery with isolated Python and no installed
  packages. Windows-specific paths were simulated, not run on Windows.
  PostgreSQL and frontend checks use CI.
- No new collection or trading. No changes to the provider policies,
  AUD 50 capital, thresholds, fees, databases, services, execution flags
  or learning. Retain original evidence privately. M4 remains open.

## 26 December 2026 - One owner-started M4 observation prepared

- [Verified #77](milestones/SPRINT.md#verified-in-pr-77). The owner
  verified the local finder. Eight folders, two older summaries, zero
  candidate or partial sets, no reported skips or truncation. The scan
  was limited to filenames and metadata in the selected locations.
- Chris authorised a single five-minute Windows observation of public
  BTC, ETH and AUD feeds. [Scope and results guide](milestones/M4.md#one-windows-observation).
  Engineering prepared a pinned Windows launcher. Its local claim survives
  an interruption or a new checkout. No observation has been run here.
- A changed book between periodic samples can produce a depth mismatch.
  Keep ordinary periodic depth separate. Take the decision and its
  actual book without yielding. Preserve original receipts and any
  missing quote times. Capture the window before offline archive export
  and compare the saved bytes and report again after reopening.
- The [offline rehearsal](../backend/tests/test_observe_m4.py) used a
  controlled clock and invented data. All 150 scheduled samples and
  both archives matched. A separate quote between polls remained in
  both archives and counted as one missing instant. A delayed sample
  kept its actual time and the missed slot. Checked interruptions,
  clock regression, startup gaps, worker failure and the shutdown deadline.
- Ruff and strict mypy passed on 97 typed files. The four new scripts
  also passed the Windows mypy target. All 1,273 backend tests passed
  with the existing TestClient warning. Checked documentation links,
  whitespace and both launcher checks on a local Git clone with Windows
  line endings. Setup and child calls were simulated in launcher tests.
  Actual Windows installation and connectivity await the owner. CI
  covers the frontend and Compose with PostgreSQL.
- No new dependencies, execution path, market policy or risk changes.
  Raw evidence stays private. The AUD 50 portfolio is unchanged. No
  live trading, real-money execution, autonomous learning or spending.
  M4-04 remains open. Inspect aggregate gaps before any further decision.

## 26 December 2026 - M4 historical comparison failed on Windows

- [Verified #78](milestones/SPRINT.md#verified-in-pr-78) on main.
  Chris completed the only authorised public observation. The saved pair
  reopened with identical bytes. Of 148 recorded decisions, 17 matched.
  The 87 AUD trade differences and 44 receipt differences are the first
  failures at 131 sampled times. Separately, 130 AUD quote times had no
  decision. Two scheduled slots were missed. [Full aggregate interpretation](milestones/M4.md#what-the-windows-report-establishes).
- The archive retains the first receipt for an AUD trade. The selection
  can use a later confirmation. Kraken's two input paths can also use
  different decimal spelling for the same value. The strict comparison
  checks the trade fields before receipts, then checks selected quotes.
  [Synthetic tests](../backend/tests/test_m4_aud_detail.py) reproduced
  these overlaps without changing any acceptance rule.
- A [controlled rehearsal](../backend/tests/test_m4_pilot_review.py)
  reproduced the sample, timing and first failure counts. The invented
  run had 87 spelling changes with changed receipts. The real cause
  distribution is unknown. Repeated receipt tests include the 65-second
  boundary. The [review](milestones/M4.md#review-the-saved-windows-evidence)
  also checks quotes independently where the trade check stopped early.
- Ruff, strict mypy on 100 typed files, Windows-target types on all six
  affected scripts, 1,340 backend tests, links and whitespace passed.
  The existing TestClient warning remains. A separate isolated Python
  rehearsal with a simulated Windows profile and local installed packages
  verified the full review path and unchanged test evidence. Windows host
  discovery and the original private pair remain untested here.
- Next for Chris is the read-only Windows review. Engineering will use
  only the aggregate result. No collector, order, fill, provider or risk
  change. No new dependencies or spending. AUD 50 simulated capital and
  every threshold remain intact. Live trading, real-money execution
  and autonomous learning remain disabled. M4 stays open.

## 26 December 2026 - M4 AUD receipt and quote findings

- [Verified #79](milestones/SPRINT.md#verified-in-pr-79) on main. Chris's
  [private Windows review](milestones/M4.md#review-the-saved-windows-evidence)
  reproduced the prior report. All 131 rejected samples used a later
  Kraken receipt. Rate text differed on 87 of those same samples. No
  numeric rate, identity or trade time difference was reported. In 37
  cases the first receipt had expired. Two overlapping quote mismatches
  were hidden by the trade check. The 130 unsampled quote times remain
  open. No access to the raw run and no further collection.
- [Synthetic logging](../backend/scripts/m4_receipts.py) keeps accepted
  publications separate from the decision tape. Verify the log digest,
  binding to the original synthetic pair, state of each transport and
  event order, including equal timestamps. Reject a historical declaration.
  Review found a publication could be credited when its original archive
  receipt came later. Added checks before, at and after that boundary.
- [Offline rehearsal](milestones/M4.md#offline-rehearsal-with-five-invented-trades)
  included repeated REST messages, stream snapshots, suppressed duplicates,
  transport ties, failures before and after storage, age limits, changed
  evidence and delayed quote publication. Sixteen invented publications
  explained 146 selections across five trades. The unchanged comparator
  still rejected 131 decisions and the engine wrote no ledger. These are
  experimental counts, not a reconstruction of the Windows sequence.
- A new counter measures the actual intersection of complete, matching
  decisions with archive times. The two historical counts of 14 need
  not cover the same samples. A synthetic comparison alone cannot be
  labelled a reproduced Windows summary.
- Local Ruff, strict mypy on 101 sources, Windows-target types on both
  affected scripts, 68 focused cases and all 1,382 backend tests passed
  with the existing TestClient warning. Links and whitespace passed.
  CI covers frontend and Compose with PostgreSQL. No local Windows run
  or public feed test. No application, service, dependency or risk change.
- M4-04 remains open. [The proposed offline evidence version](milestones/M4.md#proposed-decision-on-future-offline-evidence)
  requires an owner decision before changing simulator acceptance.
  Preserve the AUD 50 simulation and all existing thresholds. No live
  trading, real-money execution, autonomous learning or spending.

## 26 December 2026 - M4 offline publication evidence

- [Verified #80](milestones/SPRINT.md#verified-in-pr-80) on main. Chris
  approved the [new format](milestones/M4.md#approved-offline-evidence-format)
  for offline simulation only. Version 2 requires an explicit synthetic
  declaration. It cannot upgrade the historical recording or consume
  the earlier diagnostic log.
- Record each accepted AUD trade confirmation and separate quote
  arrivals and publications. Rebuild the sequence, verify both original
  archives and require decisions at every depth, retained quote and
  request time. Reject gaps before journal creation. Retain the exact
  publication references in each decision and bind the scenario to its
  separately retained digest across restarts. A digest cannot certify
  the source of a recording.
- Review caught a tied receipt being resolved to the most recent
  publication even when REST won. Resolve the selected sequence
  explicitly. Check the exact conflict reason, preserve conflicting
  identities and prevent stale quote or REST reuse after disconnect.
  The five-trade rehearsal still failed with 130 missed quote times.
- Local Ruff, strict mypy on 103 files, Windows-target type checks for
  three changed modules, 72 focused tests with async debugging and
  warnings as errors, and 1,453 backend tests passed. The full suite
  retained one TestClient deprecation warning. The SQLite probe covered
  a lost commit reply and rollback. In a separate local experiment the
  writer process exited during insert two. Fresh processes resumed and
  verified the original inputs against all 12 uninterrupted rows.
- CI runs the frontend and the disposable PostgreSQL probe. Neither
  Docker nor PostgreSQL was available locally. No new Windows run or
  public observation. No change to provider qualification, safety
  settings or AUD 50 simulated capital. Live trading, real-money
  execution and autonomous learning remain disabled.
- M4 stays open. Preserve the failed Windows result. Historical request
  and fill evidence remains unavailable. No further collection authorised.

## 26 December 2026 - M4 automated recovery and evidence checks

- Two regression tests reproduced a SQLite startup fault. Interrupting
  table creation or the first checkpoint left an unusable database.
  Start a transaction before SQLite creates the tables unless the driver
  already has one. Both tests now pass. No repair or migration of old
  ledgers is attempted.
- The [synthetic recovery tests](milestones/M4.md#automated-recovery-tests)
  covered 19 abrupt exits on SQLite. Fresh writers recovered the exact
  entries and checkpoint, including a partial fill, suspension across
  midnight and both permanent stops. Missing or altered inputs failed
  before ledger access. Replacing the archives after a reservation failed
  even when the replacement carried a new digest.
- Check cancellation timing and shared conversion liquidity after rollback
  and a lost reply. Simultaneous provider outages continued to block
  purchases until the original recovery period elapsed.
- Local Ruff, mypy on 103 files, Windows-target typing for the journal,
  129 focused tests with asyncio debugging and warnings as errors, and
  1,478 backend tests passed. One existing TestClient deprecation warning
  remains. CI runs frontend and disposable PostgreSQL checks. Docker and
  PostgreSQL were unavailable locally. Host power loss and database
  server failure were outside these process tests.
- M4 remains open. Preserve the failed historical comparison and private
  files. No further observation, change to AUD 50 simulated capital,
  thresholds or provider qualification. Live trading, real-money
  execution and autonomous learning remain disabled.

## 26 December 2026 - M4 server crashes and simulated power loss

- Reuse the 19 synthetic writer interruptions from #82 to test a private
  PostgreSQL cluster. Require actual disconnection, recovery on the same
  cluster and reconciliation before replay. Check the final database
  offline. Never address the application database.
- [SQLite tests](milestones/M4_ACCEPTANCE.md#simulated-loss-of-power)
  recovered 108 interrupted writes and 36 complete controls. Check both
  rollback and write-ahead journals. Keep durable commits intact.
- Local Ruff and mypy passed. The backend suite passed 1,484 tests with
  one existing TestClient warning. The server test was skipped locally
  because PostgreSQL binaries were unavailable. CI requires that test.
- [Review D1 through D6](milestones/M4_ACCEPTANCE.md). Keep historical
  evidence and its failure unchanged. No private inputs, collection,
  activation or changes to capital, thresholds or provider selection.
  M4 stays open pending the separate owner decision.

## 26 December 2026 - M4 offline acceptance review

- [PR #83](milestones/M4_ACCEPTANCE.md#recovery-evidence) passed backend,
  frontend and Compose checks on the reviewed revision and merged main.
  The PostgreSQL 18 test confirmed all 19 server recoveries. SQLite
  recovered all 108 interrupted writes and 36 committed controls.
- [M4-06](milestones/SPRINT.md#m4-06-evidence-review) maps D1 through D6
  to the evidence. Only explicit owner approval and merge of the
  [offline decision](milestones/M4_ACCEPTANCE.md#m4-decision-for-the-offline-simulator)
  close this scope. The original historical comparison failed. No
  historical request or fill is accepted. Existing restrictions remain.
  M5 has not started.

## 26 December 2026 - M5 offline influence registry

- [M4 closed for synthetic offline simulation](milestones/SPRINT.md#m4-handover-on-26-december).
  The historical comparison remains failed. The owner started M5 without
  expanding permissions or changing AUD 50 simulated capital or risk limits.
- [Register nine reviewed measurements](milestones/M5.md) across seven of
  the 17 planned families. Track discovery, observation and retirement.
  Store the selected source identities, times, units and versions.
  Report coverage by UTC hour separately from individual observations.
- Review found four reproducible archive ordering failures. Check depth
  identifiers and clocks across segments, validate trade timestamps in
  exchange order and reject overlapping trade ranges. A later receipt
  can fill a gap only from the first subsequent sample.
- Two regression tests cover the difference between sampling one
  trade repeatedly and observing different trades at equal prices.
  Hourly coverage now reports distinct input sets and repeats.
- Local Ruff, mypy on 108 source files and 88 focused tests with asyncio
  debugging and warnings as errors passed. The [worked example](milestones/M5.md#worked-example)
  reproduced 144 rows in independent processes with sockets blocked.
  A separate synthetic hour reopened four segments, a saved registry
  and a report. All 12,960 rows matched. See the
  [sprint results](milestones/SPRINT.md#m5-synthetic-results-on-26-december).
- PostgreSQL server binaries were unavailable locally. CI checks the
  full backend including server recovery, frontend and Compose. No
  Windows run, public collection, strategy, learning or trading. M5 stays
  open for evidence review. No profitability or reliability claim.

## 26 December 2026 - M5 evidence quality and shared inputs

- [Sprint 2](milestones/SPRINT.md#sprint-2-evidence) adds five
  calculations and reports [overlapping observations](milestones/M5.md#counting-shared-inputs).
  Hourly counts remain local to the hour. Whole-run totals use the source
  events behind available readings, even when formulas reuse trades.
- Nine new calculation cases failed before implementation and passed
  afterwards. The late-repair exercise from
  [PR #85](https://github.com/ChrisTheITstudent/AutoTrader/pull/85#issuecomment-8083281519)
  is now a permanent regression test. A shared trade counts once even
  when it appears in three different windows.
- Retain [version 1 replay](milestones/M5.md#replaying-earlier-evidence)
  with the original definitions, limits and report bytes. All 80 additional
  synthetic comparisons against the previous implementation matched.
  The new 14-formula report uses version 2. The row cap still applies.
- Local Ruff, mypy on 108 source files, Windows-target typing on five
  files and 116 focused tests with asyncio debugging and warnings as
  errors passed. No Windows runtime was used. See the PR for full tests,
  the PostgreSQL server check and post-merge verification.
- The [M4 comparison](milestones/M4_ACCEPTANCE.md#historical-result-and-decision)
  remains failed. No change to AUD 50 simulated capital, controls, data
  collection, execution, provider qualification or learning. M5 stays open.

## 27 December 2026 - M5 sampling, outages and completeness

- [Sprint 3](milestones/SPRINT.md#sprint-3-results) compares one- through
  five-second schedules on the same synthetic BTC and ETH archives.
  Verify each receipt, selected window, formula and unavailable reason.
  Keep missing source IDs separate from received but unused events.
- The [example](milestones/M5.md#sampling-and-recovery) checks two
  retained comparison digests. A three-trade window first recovers at
  second 63 on the one-second schedule and second 65 on the five-second
  schedule after a 30-second outage. Neither result selects a preferred
  cadence or implies performance on real markets.
- An initial assertion expected 120 trades at the two-second baseline.
  The first trade contributes only to a withheld window. After checking
  the actual IDs, corrected the expectation and tested all three classes.
  All 158 focused tests passed with warnings as errors and asyncio
  debugging. Ruff, mypy on 112 files and Windows-target typing passed.
  See the integration record for full CI, review and skipped checks.
- No new dependencies, network collection, runtime services or order
  paths. The AUD 50 offline simulation and all existing restrictions
  remain in force. No historical evidence was reclassified.

## 27 December 2026 - M5 acceptance review

- The [decision](milestones/M5_ACCEPTANCE.md) covers the synthetic
  offline registry only on an explicitly owner-approved merge.
  The three sprints verified versioned measurements, shared inputs,
  sampling frequency, outage recovery and evidence completeness.
  Ten families remain without formulas. There is no activation or
  profit claim. The M4 historical comparison remains failed.
- No code, thresholds, provider changes, collection, execution,
  learning or new permissions are part of this decision. The closing
  PR records review, CI and the owner decision separately.

## 27 December 2026 - M6 synthetic backtesting

- Built an [offline replay](milestones/M6.md) with fixed requests,
  M5 receipt cutoffs, M4 v2 evidence and independent ledger verification.
  Tested three matched accounts across three synthetic days under two
  cost schedules. Eleven fault cases include a midnight with insufficient
  evidence. No risk, qualification or trading control changed.
- A review found that ambient decimal precision could change helper
  calculations. Fixed precision and protected against altered inputs.
  A partial fill represented as 0.06 matched 0.060 numerically. Corrected
  the test while preserving exact byte checks for the whole report.
  Both pinned experiments reproduced. All 49 focused tests passed with
  warnings as errors. Native and Windows-target type checks passed.
  The PR records suite results, review, CI and skipped checks.
- Only synthetic, sampled performance is measured. No evidence supports
  strategy selection or profitability. No Windows execution, public data
  collection, new packages, spending, broker access, live orders or
  learning. M4 historical failure and AUD 50 simulated capital retained.
  M6 closure remains a separate owner decision.

## 27 December 2026 - M6 acceptance review

- [M6-08](milestones/M6_ACCEPTANCE.md) maps the synthetic engine to
  M0. The [implementation](https://github.com/ChrisTheITstudent/AutoTrader/pull/89)
  passed review and PR CI. The merged tree matched the tested revision.
  Independent calculations matched all 18 scenario results. The
  unverified midnight rollover still blocks new exposure.
- Closing documentation only. M6 closes on explicit owner approval
  and merge. All provider and risk rules, AUD 50 simulated capital,
  the original historical evidence and the failed comparison remain
  unchanged. No trading, new data collection or learning permission.

## 27 December 2026 - M7 synthetic strategy comparison

- Tested [momentum and mean reversion](milestones/M7.md) against cash
  and separate buy-and-hold accounts for BTC and ETH. Used four
  predeclared synthetic days with practice excluded from scoring.
  Both rules had profit factors below 1 under both cost schedules.
  No selection, training, tuning, activation or live claim.
- Checked all 40 daily results and 32 isolated hypothetical trades
  with separate calculations. Preserved M4 decisions, M5 receipt
  cutoffs, M6 accounting, AUD 50 and all restrictions. No changes
  to risk code, provider policy, dependencies, configuration or
  historical evidence. No collection or Windows runtime testing.
- Split later outcomes from entry records, guarded nested input
  integrity and tested same-instant stops. Verified the report under
  altered decimal settings. Ruff and native and Windows-target typing
  passed. See the PR for the complete suite, skipped checks and review.
  M7 closure requires a separate owner decision.

## 27 December 2026 - M7 acceptance review

- [M7-08](milestones/M7_ACCEPTANCE.md) compares the evidence with M0.
  [PR #91](https://github.com/ChrisTheITstudent/AutoTrader/pull/91)
  passed review and PR CI. The merged tree matched the reviewed files.
  Checked the guide against all 30 scored daily results and 16 summary
  figures. Mean reversion beat both passive holdings on the baseline
  reversal day. Neither rule covered its losses across all test days.
- Closing documentation only. M7 closes on explicit owner approval
  and merge. Retain AUD 50 simulated capital, all existing controls,
  the original historical evidence and failed M4 comparison. No
  activation, learning, new collection or permission to start M8.

## 27 December 2026 - M8 offline machine learning

- [M8](milestones/M8.md) fits an incremental logistic model in a fixed,
  explicitly invoked experiment. Two cost cases use the same 192
  synthetic examples. The initial generator repeated earlier examples.
  Discarded those results and verified disjoint inputs across blocks.
- Recomputed every feature and hypothetical outcome independently.
  Eight outcomes matched M7 replays through M4. The challenger lost to
  the earlier success rate on probability error in both final tests.
  Flagged both blocks with the reversed relationship and
  reproduced its forecasts after restoring the original checkpoint.
- All 74 focused tests passed with warnings as errors. See the PR
  for suite results and skipped checks. Retain AUD 50 simulated
  capital, existing limits and historical failure. No training service,
  model activation, new data, live execution, spending or learning
  between runs. M8 closure remains a separate owner decision.

## 27 December 2026 - M8 acceptance review

- [M8-08](milestones/M8_ACCEPTANCE.md) maps the study to M0.
  [PR #93](https://github.com/ChrisTheITstudent/AutoTrader/pull/93)
  passed review and PR CI. The merged tree matched all 18 reviewed
  files. Separate calculations reproduced all 24 sets of fitted
  weights and training counts. The simple earlier rate beat the
  challenger on probability error under both cost assumptions.
- Closing documentation only. M8 closes on explicit owner approval
  and merge. Preserve AUD 50 simulated capital, every control and
  the original historical evidence and failure. No activation,
  autonomous learning, collection or approval to start M9.

## 27 December 2026 - M9 synthetic offline optimisation

- [PR #94](milestones/SPRINT.md#verified-in-pr-94) closed M8 for
  offline experiments. Recorded approval for [multi-account tabs
  and 30 days of learning before qualification](requirements/M0.md#simulation-accounts-and-qualification).
  No clock or service started.
- [M9](milestones/M9.md) compares six alternatives and a reference
  on distinct synthetic periods. All six lost to the reference in
  both validation cost cases and on worst block error. Froze the
  choice before generating the test periods. Retained all failures.
- Recomputed 192 input pairs and 384 hypothetical labels. Separate
  arithmetic verified 46 fitted states, 1,008 validation forecasts,
  192 final forecasts and 96 quote decisions. Holding the same
  24 choices fixed reversed the sign under higher costs and delay.
- All 55 focused checks passed with warnings treated as errors.
  See the implementation PR for complete suite evidence. Retain
  AUD 50, every safety threshold and the historical failure. No
  additional data, spending, activation, execution, autonomous
  learning, continuous optimisation or qualifying credit.

## 27 December 2026 - M9 acceptance review

- [M9-08](milestones/M9_ACCEPTANCE.md) maps the fixed search and
  its limitations to M0. [PR #95](https://github.com/ChrisTheITstudent/AutoTrader/pull/95)
  passed review and PR CI. The merged tree and all 21 changed files
  matched the review. The reference abstained at every instant.
  Repricing the same two-input choices under stress reversed the sign.
- Closing documentation only. Explicit owner approval of the reviewed
  revision and merge are required. Retain AUD 50, all restrictions,
  historical evidence and the M4 failure. Neither the approved dashboard
  design nor the 30-day learning requirement activates a new service.

## 27 December 2026 - M9 handover and M10 dashboard

- [PR #96](milestones/SPRINT.md#verified-in-pr-96) closed M9. Updated
  the [owner guide](USER_GUIDE.md#what-has-been-tested), M9 technical
  handover and the development checklist for every milestone.
- [M10](milestones/M10.md) displays three synthetic windows with
  independent primary, challenger, stress, BTC, ETH and cash accounts.
  The Learning tab preserves the M9 decision. All actual clocks and
  trade credits remain zero. No market, broker or trading access.
- Verified precision, 792 account marks, all 34 fills, projections,
  account isolation, exports and replay behaviour. Fixed an opening
  chart using the closing colour and added a five-second timeout for
  stalled diagnostics. Tested both corrections in Chromium.
- Refreshed the user walkthrough, nine screenshots and relevant guides.
  Added a separate [M13 rehearsal](USER_GUIDE.md#how-i-would-use-this-in-m13).
  Local checks passed 31 frontend and 1,899 backend tests. One local
  PostgreSQL binary skip and the existing TestClient warning remain.
  Windows first-use and forward evidence remain outstanding.

## 27 December 2026 - M10 acceptance review

- Verified the [implementation](https://github.com/ChrisTheITstudent/AutoTrader/pull/97)
  against the reviewed revision. PR CI passed 1,900 backend tests
  (including 19 PostgreSQL crash cases) and 31 frontend tests.
  The build, audits and Compose checks passed.
- Rechecked the [user guide](USER_GUIDE.md), screenshots, [technical
  notes](milestones/M10.md) and M13 instructions. The [acceptance
  review](milestones/M10_ACCEPTANCE.md) records limits and follow-up.
  Refresh affected guides again at each subsequent milestone.
- Closure requires Chris's approval and merge of the reviewed revision.
  Synthetic display only. Retain AUD 50, every safety control, prior
  losses and the failed M4 comparison. No qualification credit,
  observations, execution, training or broker access.

## 27 December 2026 - M11 local practice

- Verified [M10 closure](https://github.com/ChrisTheITstudent/AutoTrader/pull/98#issuecomment-8118155893) and its unchanged tree on main. Carried the owner request for [M13 monitoring and charts](milestones/M13_MONITORING.md) into the requirements.
- Implemented [authenticated diagnostics and audit checks](milestones/M11.md). Tested malformed, disconnected, stalled and restarted service cases. Corrected immediate local port reuse after shutdown. Isolated old database volumes. Bounded database waits.
- Exercised synthetic backup and restore with two archives, three separate stores and two refused resumes. Preserved AUD 50, all limits, the original historical evidence and failed comparison. No new collection, funding, real orders or learning.
- Updated the [user guide](USER_GUIDE.md), changed screenshots, architecture, operating and security instructions. Tested on Linux with Chromium. Windows first use, production access and durable off-device recovery remain unverified.

## 27 December 2026 - M11 acceptance review

- Verified [PR #99](https://github.com/ChrisTheITstudent/AutoTrader/pull/99)
  and the matching merge on main. PR CI passed 1,961 backend
  tests with 19 PostgreSQL crash cases, 39 frontend tests, build,
  audits, temporary access checks and Compose recovery.
- Rechecked the [user guide](USER_GUIDE.md), [technical guide](milestones/M11.md)
  and [M13 requirements](milestones/M13_MONITORING.md). Clarified
  renewal after expiry for the terminal and container workflows.
  The [acceptance review](milestones/M11_ACCEPTANCE.md) records
  interrupted checks, the isolated test rerun and remaining limits.
- Chris retains the decision on the closing revision. The decision is
  limited to synthetic offline reliability and security. Retain all
  safety controls, AUD 50 simulated capital per scenario, prior losses,
  the failed M4 comparison and zero credit. No later milestone starts.

## 27 December 2026 - M12 synthetic multi-market comparison

- Verified the [M11 merge and CI](https://github.com/ChrisTheITstudent/AutoTrader/pull/100#issuecomment-8119248737)
  before opening the [M12 sprint](milestones/SPRINT.md#m12-goal).
- Added the [catalogue and comparison](milestones/M12.md), seven
  scheduled observations, same-ticker venue isolation, distinct USD
  and USDT rates, whole and fractional quantities and decimal costs.
  Kept M2 provider checks and M4 execution scope unchanged.
- Tested late receipts, session boundaries, restarts, thin depth,
  minimums, interrupted reads and exact limits. The 49 rows have
  19 ordinary cost estimates, 6 estimates exceeding limits, 9 gaps
  and 15 closures. No orders, earnings, learning or credit.
- Verified the [owner workflow](USER_GUIDE.md#compare-markets)
  in Chromium on Linux including failed file verification and a
  private service restart. Updated the screens and [M13 plan](milestones/M13_MONITORING.md).
  Windows first use and all real-world market access remain unverified.

## 27 December 2026 - M12 acceptance review

- Verified the reviewed [PR #101](https://github.com/ChrisTheITstudent/AutoTrader/pull/101)
  and the matching merge on main. PR CI passed 2,003 backend tests,
  43 frontend tests, build, dependency audits and Compose checks.
- Rechecked the [user guide](USER_GUIDE.md#compare-markets) and
  [technical guide](milestones/M12.md) against the reviewed screens,
  the comparison file and the [M13 monitoring plan](milestones/M13_MONITORING.md).
  The [review](milestones/M12_ACCEPTANCE.md) records results and limits.
- Chris retains the closing decision. Retain AUD 50 simulated capital,
  safety thresholds, original evidence, restrictions and zero credit.
  No later milestone or real-world service starts.

## 27 December 2026 - M12.1 intelligent exit management

- Verified the [M12 handover](milestones/SPRINT.md#verified-in-pr-102).
  Chris authorised synthetic development and evaluation only.
- Rebuilt [all exit trials](milestones/M12_1.md) with earlier price
  information, independent M4 ledgers and a separately frozen model
  per cost profile. Tested stops, missing evidence, delayed settlements,
  an unfilled limit, future price changes and disagreements between
  otherwise tied rules. Higher costs reversed the mean Hybrid gain.
- Verified [Exit lab](USER_GUIDE.md#compare-exits) in Linux Chromium
  including keyboard and pointer use, narrow screens, altered file
  refusal and restoration. Refreshed the guides and screenshots.
  Windows first use is still outstanding. No private data used.
- Preserved the historical failure, all safety limits, simulated AUD 50
  and [M13 plan](milestones/M13_MONITORING.md). No rule is promoted,
  no clock started and the closing decision remains with Chris.

## 27 December 2026 - M12.1 acceptance review

- Rechecked [PR #103](https://github.com/ChrisTheITstudent/AutoTrader/pull/103)
  and the [reviewed evidence](milestones/M12_1_ACCEPTANCE.md#implementation-and-checks).
  Verified the complete implementation tree and all 44 changed files.
- Compared original and recalculated request times under stress.
  Leaving out a single rising path reversed the sign of the stressed
  trailing result. Leaving out a missed sale reversed the sign of
  the stressed Hybrid result. No rule was selected or retuned.
- Rechecked the [owner guide](USER_GUIDE.md#compare-exits), screenshots,
  [reproduction steps](milestones/M12_1.md#rebuild-and-verify) and the
  [M13 handover](milestones/M13_MONITORING.md#inspect-a-simulated-exit).
  Keep all restrictions, AUD 50, original evidence and zero credit.
  Owner approval and a verified closing merge are required.

## 28 December 2026 - M12.2 advanced ML and profitability

- Rechecked [M12.1 integration](milestones/SPRINT.md#verified-in-pr-104).
  Chris approved offline synthetic development and comparison.
- Built [16 independent account comparisons](milestones/M12_2.md)
  with matched earlier inputs, explicit abstention, alternative
  durations and a frozen policy. Compared earlier-error correction,
  market reversals and higher costs. Rebuilt all 432 ledgers and
  768 policy results. The only positive dashboard mean depended on
  an unsold position. No model is promoted.
- Tested pending-sale restarts on SQLite. Preserved missing marks
  when an order was uncertain and verified a confirmed fill once.
  Checked the [ML lab guide](USER_GUIDE.md#compare-machine-learning-accounts),
  keyboard and pointer controls, narrow displays and eight screenshots.
  Windows first use remains unverified.
- Retain all controls, historical failures, simulated AUD 50 and
  zero qualification credit. No automatic learning, collection,
  live trading or later milestone starts.

## 28 December 2026 - M12.2 acceptance review

- Rechecked [PR #105](https://github.com/ChrisTheITstudent/AutoTrader/pull/105),
  the complete reviewed implementation and [acceptance evidence](milestones/M12_2_ACCEPTANCE.md).
  Both XGBoost variants lost money on average under both cost
  profiles. Retain the failed LightGBM audit and the CatBoost
  exclusion. No dependency exception or model promotion.
- Reconciled 16 dashboard accounts and compared original choices
  under stress. Reviewed the [user guide](USER_GUIDE.md#compare-machine-learning-accounts),
  [technical guide](milestones/M12_2.md), eight changed screenshots
  and [M13 tracking requirements](milestones/M13_MONITORING.md).
- Preserve every restriction, negative result, simulated AUD 50
  and zero credit. Closure requires Chris's approval of the reviewed
  closing revision. No later milestone starts automatically.

## 28 December 2026 - M12.3 synthetic competition

- Verified the [M12.2 merge](https://github.com/ChrisTheITstudent/AutoTrader/pull/106#issuecomment-8122052656)
  and matching local tree. Retain all earlier studies and the failed
  M4 historical comparison.
- Added the reviewed registry, challenger retirement and rollback,
  matched sequential replay, two custom rules and adaptive selection.
  Rebuilt all 648 [synthetic outcomes](milestones/M12_3.md) from M4
  ledgers. Independently checked selection, net amounts, fees,
  drawdown and higher-cost sensitivity. Adaptive lost under both
  profiles. The only positive baseline mean reversed at higher costs
  for the same choices.
- Reviewed [Competition](USER_GUIDE.md#compare-competing-models),
  loss and forecast alerts, probability ranges, browser controls,
  responsive layouts, refusal of missing and changed data and all
  ten refreshed Profit lab screenshots. Retained the
  [M13 requirements](milestones/M13_MONITORING.md). Windows first
  use remains unverified. No new permission, service, data collection,
  autonomous learning, model promotion or progress credit.

## 28 December 2026 - M12.3 acceptance review

- Reviewed [the synthetic implementation](https://github.com/ChrisTheITstudent/AutoTrader/pull/107)
  and the [financial comparison](milestones/M12_3_ACCEPTANCE.md#financial-comparison).
  Checked all 18 table rows against the replay. The three Consensus
  wins were concentrated in the first four episodes. Removing any
  one of those gains reversed the sign of the baseline mean.
- Verified isolated tests after local proxy-related setup failures,
  the independent risk replays, separate cost comparisons and the
  [guide](USER_GUIDE.md#compare-competing-models). Keep earlier
  failures, checks and limitations visible. No model qualified.
- Closure requires owner approval of the reviewed documentation,
  unchanged revisions and successful checks. Retain AUD 50 per
  independent simulation and all controls. M13 remains unstarted.

## 28 December 2026 - M13 synthetic tracking and qualification rehearsal

- Verified [M12.3 integration](milestones/SPRINT.md#verified-in-pr-108).
  Recounted the [forecast warning comparisons](milestones/M12_3.md#deterioration-and-recovery).
  Adaptive had too few completed forecast sales to assess deterioration
  in either profile. Preserve the losses and failed M4 validation.
- Started [M13 engineering](milestones/M13.md) using the pinned M7
  ledger. The optional [publisher](../backend/scripts/practice_tracker.py)
  records 132 checkpoints over three independent windows. Each
  checkpoint covers six accounts. The protected local reader verifies
  the current run before returning its latest observation.
- Added the [Accounts tracker](USER_GUIDE.md#follow-the-synthetic-tracker)
  with an offline preview, account comparisons and interactive charts
  for equity, net profit and drawdown. Keep missing prices, confirmed
  fills, open holdings and stop drills distinct.
- Checked the separate [qualification rehearsal](../backend/app/qualification.py).
  After 30 example learning days, day 90 had 60 paper days and 480
  completed trades. Day 95 reached 65 and 500. A missing hour reduced
  the example to 64 days and 493 trades. An unresolved final sale
  left 499. Conflicting evidence invalidated the counts. All five
  examples earned zero credit. The counting rules remain illustrative.
- M13 remains open. The [forward trial requirements](milestones/M13_MONITORING.md)
  remain outstanding. No learning or paper clock has started. Retain
  AUD 50 per independent simulated account and all safety thresholds.
  No collection, autonomous learning, trading service or real funds.

## 28 December 2026 - M13 midnight evidence

- [Sprint 2](milestones/SPRINT.md#sprint-2-goal) follows the tracker
  with a continuing-account rehearsal. The reviewed publisher also
  completed all 132 observations in a separate native Linux run.
- [Eight cases under two cost profiles](milestones/M13_BOUNDARY.md)
  verify recovery of the exact journal across Brisbane midnight. Each
  replays a lost reply before midnight, a rolled-back write and a lost
  reply after the boundary commit. Check pending purchases and sales,
  partial fills, uncertainty, fees, drawdown peak and durable stops.
- A partial fill reported 0.06 BTC and the matching sale reported
  0.060 BTC. Compare quantities as exact decimals while retaining the
  byte-for-byte journal comparison within each case.
- Every case withheld the cross-day return. M4 and M6 safeguards remain
  unchanged. The [evidence proposal](milestones/M13_BOUNDARY.md#decision-reserved-for-chris)
  needs owner review. No forward trial, real data, autonomous learning,
  activation, real funds or qualifying credit. Keep AUD 50 per account.

## 28 December 2026 - M13 synthetic midnight evidence prototype

- Chris approved [the isolated study and tests](milestones/M13_BOUNDARY.md#decision-reserved-for-chris).
  [Sprint 3](milestones/SPRINT.md#sprint-3-goal) retains the #110
  refusal cases as controls. No existing runtime or safety code changed.
- Compared eight pinned synthetic opening journals through two day
  boundaries. The shorter M4 controls matched the last valuation
  and withheld returns. The [illustrative results](milestones/M13_PROTOTYPE.md#results)
  include both gains and losses on open positions. Realised profit
  and all qualification credit remain zero.
- Review found that an invalid later row could conceal a prior stop
  or suspension. Validate in order and retain verified earlier results.
  Check lost replies, rollback, damaged prefixes and changed evidence.
- Linux Python 3.12 passed 94 focused tests, including the 16 original
  cases. Ruff and strict type checks passed including the Windows type
  target. Five separate process runs emitted identical reports. No
  Windows runtime, physical power loss or real-source continuity claim.
- Keep AUD 50 per account and every gate. Integration needs separate
  review. No collection, learning service, operational paper account,
  live execution or real funds. M13 remains open.

## 28 December 2026 - M13 evidence review and documentation

- [PR #111](milestones/SPRINT.md#prototype-results-in-pr-111) kept
  the study separate from the application. The local Linux run passed
  2,195 backend tests. It skipped the PostgreSQL crash test because
  local server binaries were unavailable. The PR checks ran it
  successfully. One existing Starlette deprecation warning remains.
- Additional local checks covered individual updates at 500 ms
  intervals, restart at every record and deletion of each record in
  turn. These checks used synthetic data. They establish no external
  source coverage, physical power loss recovery or profitability.
- Added [seven writing targets](DOCUMENTATION.md) from Chris's guidance.
  Apply the strictest target to warnings and operating steps wherever
  they appear. The percentages describe the intended writing style.
  Formal ASD-STE100 conformity has not been assessed.
- Updated the README, security instructions, Windows guide, architecture
  notes and M13 manuals. Checked the worked values against all eight
  report entries. The Windows instructions still need an owner-host
  test. No settings, authorisations or software behaviour changed
  in this documentation revision.

## 28 December 2026 - M13 synthetic midnight integration

- Chris approved the [M4 and M6 integration](milestones/M13_INTEGRATION.md)
  using synthetic evidence only. Continued the existing opening journal.
  Rechecked M4 decisions against a separate receipt before M6 released
  either daily result. The original prototype report remained byte-identical.
- Review found that excluding an invalid closing record could hide the
  missing boundary and the evidence error count in M6. Preserve both.
  Withhold the current valuation and dependent returns.
- A manual stop and a valid close can have the same record number.
  Check the expected receipt against the verified journal. Test a
  replacement at the same length and a rollback to a shorter copy.
- A new test initially compared two decimal quantities as formatted
  text. It now compares the exact numerical holding. The journal and
  original recording remain unchanged.
- [Local evidence](milestones/SPRINT.md#additional-local-checks)
  includes 163 focused tests, 440 missing records and 240 abrupt
  process exits. Ruff and strict mypy passed, including the Windows
  type target. This does not verify Windows execution or real providers.
- Keep old refusals and the failed historical comparison. Retain AUD
  50 per independent account, every limit and zero credit. No new
  collection, autonomous learning, trading service or real funds.

## 28 December 2026 - M13 read-only midnight chart

- [Profit lab > Midnight](USER_GUIDE.md#inspect-the-midnight-chart)
  displays eight verified histories and six withheld results from the
  integrated exercise. The command-line report remained byte-identical
  after the example generator was shared with the dashboard builder.
- The builder reproduces all 257 records and checks each account
  against M4 and M6. A separate test compares the exact saved file
  and its digest. A changed file blocked the display in Chromium.
- Linux Chromium checked all 14 selections at widths of 320, 390, 768,
  1,100 and 1,440 pixels. Keyboard inspection matched the time and
  equity for each record. Pointer and emulated touch checks passed.
  Updated the ten earlier Profit lab screenshots and added two
  examples of the midnight chart.
- The tracker stopped protected reads when the user left Accounts.
  The first test expected the code field to be visible immediately
  on return. The tracker opens in Preview. The corrected check selected
  Follow local and confirmed a blank code field. Pauses, restart and
  expired access still required verified data and local access.
- The production build and 79 frontend tests passed. No physical
  mobile device or Windows runtime check. No new endpoint, permission,
  collection, autonomous learning, operational trading or qualification.
  All independent starting balances remain AUD 50.

## 28 December 2026 - M13 orders across midnight

- Chris approved separate synthetic order evidence and reconciliation.
  The [order guide](milestones/M13_ORDERS.md) covers 32 cases. All 16
  complete results reconcile both sides of the close. The other 16
  withhold both windows. The previous integration report is byte-identical.
- The first review found that a missing reply could obscure a separately
  scheduled emergency. The reader now applies that emergency even if
  the close or same-time reply is missing or late. Four tests cover
  those combinations and a lost acknowledgement after commit.
- Linux passed 66 focused order tests. A separate SQLite exercise removed
  each individual non-header record from every path. All 448 omissions
  withheld the result. All 336 forced process exits reproduced the
  reference state and report after recovery or verification of the seal.
  The interruption points were before insertion, before commit and after
  commit at each reachable record from 8 through 11.
- The [trailing review](milestones/M13_TRAILING.md) tested five distances
  with the same activation gain and two cost profiles. Seven focused
  tests checked the existing rule and the matched prefixes. No rule
  changed. No new operational data or qualification credit.
- The Linux serial run passed 2,317 tests before the seven sensitivity
  checks were added. The PostgreSQL server test skipped locally because
  the binaries were absent. One existing Starlette warning remains.
- Repeated CI timeouts occurred in the full backend run. The ten-minute
  ceiling stays in place. The [CI check](../backend/tests/ci_suite.py)
  runs two pytest processes on the same host. It compares all collected
  test identifiers with the combined passes. Failure, omission, skipping
  or duplication fails the check. No extra host, dependencies, permissions
  or longer time allowance. The local run completed in 4 minutes 42
  seconds. It correctly rejected 2,324 passes out of 2,325 collected
  because the PostgreSQL test could not run. CI must pass all 2,325.
- Frontend tests passed (84), as did the production build, Ruff and
  Linux and Windows type checks. Linux Chromium checked every record
  in both viewers at five widths from 320 to 1,440 pixels. The browser
  refused each altered file. An early automation selector also matched
  the result heading. The exact field label resolved that ambiguity.
  Added two screenshots and refreshed both fixed-position examples.
  No physical power-loss, Windows runtime or mobile-device claim.
- M13 remains open. Preserve the failed historical comparison, AUD 50
  per independent account, every safety control and zero credit. No
  provider changes, collection, autonomous learning, operational paper
  trading, broker access, live trading or real-money execution.

## 28 December 2026 - M13 late orders and adaptive exits

- Rechecked the [PR #115 integration](milestones/SPRINT.md#verified-in-pr-115).
  Chris approved separate [late replies](milestones/M13_LATE.md)
  and [adaptive exit evaluation](milestones/M13_ADAPTIVE.md) only.
  M13 remains open. Preserve the historical failure, original
  unresolved purchases, tracker, charts and qualification gates.
- Verified four original receipts and eight alternative statements.
  A race test exposed a linked stop during the final parent read.
  The new checkpoint and entry check rejects the obsolete receipt.
  A test helper closed an in-memory database before comparing it.
  File-backed fixtures now test the actual reopen. All 36 new backend
  tests passed. The two-worker retry check passed 12 repeated runs.
- A separate Linux check terminated a child process immediately before
  insertion, before commit and after commit for both the checkpoint
  and posting in each example. All 48 SQLite recoveries passed integrity
  checks and reproduced the original parent, linked receipt and account.
  This does not establish cross-database atomicity or physical power-loss
  recovery. A seal never permits a fresh order.
- The two full exit comparisons reproduced byte for byte. The
  [dashboard verifier](../backend/scripts/verify_adaptive.py) checked
  the exact full result and projection. The duration report digest
  with a final LF is
  `05ca9a3967c5198c9b7b8aaa6cecb90cb81e0e68bc4be032bd860b1d6348a948`.
  Rechecked 192 earlier trailing observations across costs, intervals
  and timing variants. Reviewed all 1,920 rule results including fees,
  execution delay, open marks, differences and reused journal identities.
  The four onset times reproduced the same 12 original cases and
  36 additional cases independently. Rechecked all 1,440 alignment
  results against the separate runs. The timing report digest with
  a final LF is
  `ccc96d303598377dd61207d47ee3526f485684fac322cb098949533a0bb39e69`.
  Count the 360 original duration results only once. In total the
  two experiments cover 3,000 rule results and 917 replays. The full
  experiments run separately from the fast CI checks.
- The initial local parallel suite passed 2,358 tests. It correctly
  rejected one PostgreSQL skip because server binaries were missing.
  The existing Starlette deprecation warning remains. Added a test for
  the four onset times and a test for a conflict before posting. A
  conflict now records the conflicting message separately from a
  manual stop. CI must verify all 2,361 tests on the reviewed commit.
- Linux Chromium checked 120 exit selections and eight late outcomes
  at 320, 390, 768, 1,100 and 1,440 pixels. Changed bundles were refused.
  Keyboard, pointer and emulated touch checks made no service requests.
  Updated both screenshots, user and technical guides. All 90 frontend
  tests, the production build, Ruff and type checks for Linux and Windows
  passed. Windows runtime and physical mobile devices remain unverified.
- No setting, active risk policy, operating permission or learning
  process changed. Retain AUD 50 per account, all thresholds, blocked
  exposure and zero credit. The next material risk decision concerns
  [continuation after a late reply](milestones/M13_LATE.md#next-decision).

## 28 December 2026 - M13 first verified interval after a late reply

- Verified [PR #116](https://github.com/ChrisTheITstudent/AutoTrader/pull/116#issuecomment-8133468378)
  and the merged tree before starting [sprint 8](milestones/SPRINT.md#sprint-8-goal).
  Chris approved continuation on synthetic evidence after reconciliation.
- Added a [single continuation](milestones/M13_CONTINUATION.md).
  M4 verifies the original unresolved order and one confirmed posting.
  M6 checks the retained balance and new valuations. A separate claim
  rejects a second history in the same exercise directory. The original
  two journals and the earlier unavailable result stay intact.
- Rebuilt all 32 cases and matched the dashboard file byte for byte.
  Of 112 observations, 40 belong to the eight complete cases. Keep
  the change unavailable for 24 interrupted examples. The original
  [M4 comparison](milestones/M4_ACCEPTANCE.md#historical-result-and-decision)
  remains failed.
- All 20 new Python tests passed. Corrected a missing valuation on a
  cash-only path and distinguished a manual stop from a scheduled stop
  at the same sequence. Checked for journal changes during verification.
  A separate Linux probe forced 30 abrupt exits across five observations,
  both outcomes and three write stages. All SQLite integrity checks,
  exact restarts and prior receipts matched. This cannot prove recovery
  from physical power loss or replacement of an entire exercise.
- Ruff, Linux and Windows type checks, 93 frontend tests and the
  production build passed. Linux Chromium inspected all 112 records
  at widths of 320, 390, 768, 1,100 and 1,440 pixels. Altered evidence
  was withheld. Updated the screenshots, guides and [owner testing
  requirements](milestones/M13_OWNER.md). Windows runtime remains
  unverified. No personal replay test is needed.
- The owner wants live market data for the first dashboard test.
  Recorded a separate read-only proposal. No collection, new trading
  rule, autonomous learning, operational simulation, trading access,
  real funds or credit. AUD 50 per account and all limits remain.
