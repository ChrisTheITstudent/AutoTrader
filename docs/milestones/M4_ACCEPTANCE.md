# M4 offline risk review

**Open on 26 December 2026.** This review covers one simulated AUD 50
account shared by BTCUSDT and ETHUSDT. Chris approved [D1 through D6](M4.md#approved-behaviour)
and [version 2 evidence](M4.md#approved-offline-evidence-format) for offline
simulation. All safety thresholds and provider rules remain in force.
Live trading, real-money execution and autonomous learning stay disabled.
No further public market data collection is authorised.

## Synthetic results through PR #82

The [integration record](https://github.com/ChrisTheITstudent/AutoTrader/pull/82#issuecomment-8078324246)
ties the reviewed files to [merged main](https://github.com/ChrisTheITstudent/AutoTrader/commit/2ea2b72f87eab27f7438dabb897195b8ec9ad18a).
Backend, frontend and Compose passed on [the PR](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51859347732)
and [main](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51859656804).
All six rows below use invented prices and events. The amounts are in AUD.

| Decision | Verified behaviour | Supporting tests |
|---|---|---|
| D1. Independent checks | The simulator rechecks permission at settlement. With the primary and OKX unavailable, neither asset could buy even with a Kraken reference. The final millisecond of the recovery hold still blocked a purchase. Missing, late or substituted evidence failed verification. | [Outages](../../backend/tests/test_risk_recorded_outages.py), [publications](../../backend/tests/test_publications.py), [replay integrity](../../backend/tests/test_publication_integrity.py) |
| D2. Shared account | The lowest of 25, remaining cash and half the lower of current and projected equity constrained both holdings. A reservation of 9.16830915 survived rollback. Cancelling one millisecond before settlement prevented the fill. At settlement or one millisecond later, 0.06 BTC filled once and 0.001 was cancelled. ETH could use only the remaining conversion liquidity. | [Exposure](../../backend/tests/test_risk_pricing.py), [partial fills and cancellation](../../backend/tests/test_publication_cost_recovery.py) |
| D3. Loss after costs | The initial 0.5% allowance was 0.25. After reducing both exit bids by 1% and applying fees, the example loss was 0.22149946. A possible partial fill below the stressed exit minimum blocked the full request. The model cannot guarantee an exit price. | [Fees and loss](../../backend/tests/test_risk_pricing.py), [minimum exit size](../../backend/tests/test_risk_saved_costs.py), [reassessment](../../backend/tests/test_risk_edges.py) |
| D4. Daily suspension | From 50, equity of 49.00000001 stayed above the 2% loss boundary. At 49 or below, purchases stopped for the Brisbane day. A verified midnight released the daily suspension. Isolated samples spanning midnight left it in force after restart. | [Thresholds](../../backend/tests/test_risk_limits.py), [verified midnight](../../backend/tests/test_risk_boundaries_sql.py), [missing boundary](../../backend/tests/saved_risk_probe.py) |
| D5. Peak loss | From a peak of 60, equity of 54.00000001 remained above the stop. At 54 or below, the 10% decline stopped the run. In the replay a peak of 60.68545394 survived a missing valuation. The next value of 49.91422876 sealed the ledger with both holdings intact. | [Exact limits](../../backend/tests/test_risk_limits.py), [saved account](../../backend/tests/saved_risk_probe.py) |
| D6. Permanent stops | A manual stop retained BTC and the pending ETH reservation. No ETH fill followed. Lost replies and competing stop requests caused no duplicate posting. Restart allowed verification of both kinds of sealed ledger and refused further simulation. | [Competing stops](SPRINT.md#verified-in-pr-74), [writer exits](../../backend/tests/process_recovery_probe.py), [ledger checks](../../backend/tests/test_risk_journal.py) |

A permanent stop takes precedence over the daily suspension. Midnight
cannot clear a stop, an unresolved order or the recorded peak.
The [M3 checks](SPRINT.md#verified-in-pr-73) retained both older replay
versions and their stops. Neither can authorise an M4 order. The
[request review](../../backend/tests/test_risk_plan_review.py) retained
recorded vetoes even when the same sample had a conflicting receipt.

## Recovery evidence

In [the writer tests](M4.md#automated-recovery-tests), SQLite and disposable
PostgreSQL each recovered from 19 abrupt client exits. The tests compared
committed rows and checkpoints with uninterrupted replay. The partial
purchase case ended with 31.96398200 cash and 0.036018 in fees. SQLite
also passed separate local checks with rollback and write-ahead logging.
These results cover writer failure. Two further tests cover failures
below the client process.

### PostgreSQL server crashes

The [server test](../../backend/tests/test_risk_server_crash.py) creates
its own disposable database cluster. A local Unix socket is its only
connection. The server accepts no TCP connections. The test checks
synchronous commits, full page writes, disk synchronisation and page
checksums. It requests immediate shutdown without a clean checkpoint
at each of the [19 writer fault points](../../backend/tests/process_recovery_probe.py).
The earlier Compose database is separate and stays up.

A broken connection must be observed. Every restart must have a new
start time, the same cluster identity and a fresh automatic recovery
log. The test checks the committed rows and checkpoint before continuing
the simulation. If the server committed a fill and the application
missed its reply, that fill must already exist exactly once. The final
clean shutdown permits an offline page checksum check. A missing server
installation fails GitHub CI. Local runs without the binaries report a skip.

### Simulated loss of power

The [SQLite tests](../../backend/tests/test_risk_power_loss.py) use real
pages, rollback journals and write-ahead logs from temporary ledgers.
Small pages and a small cache force writes during a transaction. Full
synchronisation stays on. Each file set is reopened independently,
without a cached index. SQLite must pass its integrity check and return
the expected rows and account before replay. A pending stop is reconciled
before any pending purchase can settle.

| Storage image | Expected result | Cases across both modes |
|---|---|---:|
| Current writes lost | Previous commit survives | 36 |
| Incomplete transaction | Uncommitted changes disappear | 36 |
| Partially written page or final frame | Previous commit survives | 36 |
| Completed commit | New checkpoint and matching row survive together | 36 |

Each mode covers 13 commits through the peak-loss stop, four through
a partial purchase and a shared conversion quote, and one manual stop.
The 144 local checks passed. The model preserves previously durable
bytes. It does not cut physical power, simulate arbitrary device failures
or prove that a storage controller honours a flush. PostgreSQL server
interruptions leave the host operating system running.

## Historical result and decision

**M4-04 failed strict comparison.** The [Windows observation](M4.md#what-the-windows-report-establishes)
matched 17 of 148 decisions. The [offline review](M4.md#review-the-saved-windows-evidence)
found later AUD receipts in all 131 unmatched samples. Two quote
differences overlapped those samples. Separately, 130 archived quote
times had no decision. The recording had no order plan or ledger, so
historical requests and fills remain untested. Keep the original private
files and failed result. Neither the [M3 summary](M4.md#why-the-earlier-windows-hour-cannot-be-reused)
nor an invented confirmation sequence can supply the missing evidence.

- **Engineering** owns recovery verification. Record server and simulated
  power-loss outcomes against the exact revision and identify what each
  fault could discard. Keep historical validation separate.
- **Project manager** tracks the evidence and unresolved criteria on
  the [sprint board](SPRINT.md). In the next sprint, pair every recovery
  claim with the last confirmed transaction and the first transaction
  whose outcome is uncertain.
- **Chris** retains the decision on any deferral of historical validation
  and explicit approval of a milestone-closing PR under the
  [development protocol](../../CONTRIBUTING.md). Synthetic success alone
  does not change the historical result or close M4.
