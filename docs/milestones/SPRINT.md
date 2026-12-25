# AutoTrader sprint board

**M4 sprint 1 | 26 to 31 December 2026, Brisbane | Verify evidence behind offline decisions**

## Sprint goal

Demonstrate that an independent offline check can refuse unsafe
simulated exposure and reproduce its decision after a restart. Use one
AUD 50 portfolio. Preserve all safety limits and provider qualifications.

On 26 December Chris approved D1 through D6 for offline simulation only,
as documented in [PR #71](https://github.com/ChrisTheITstudent/AutoTrader/pull/71)
at `362469b99f73758c27bcc5cca38537f8d80d4863` and
[merged on main](https://github.com/ChrisTheITstudent/AutoTrader/commit/5a17cf726dd41aaeef4e1683c3a9b273675f2025).
Chris also approved the [offline evidence format](M4.md#approved-offline-evidence-format)
from [PR #80](#verified-in-pr-80) on 26 December. M4 remains open.
No further public data collection, live or real-money execution,
autonomous learning, provider changes or new spending are authorised.

| Priority | Work and owner | State | Evidence to finish |
|---|---|---|---|
| 1 | M4-01. Engineering | Done | [Baseline](M4.md#existing-evidence-and-remaining-work) maps settlement, valuation and recovery. Five new cases cover exposure, fees and remaining cash. |
| 2 | M4-02. Project manager and Chris | Approved | [D1 through D6 as reviewed](https://github.com/ChrisTheITstudent/AutoTrader/blob/362469b99f73758c27bcc5cca38537f8d80d4863/docs/milestones/M4.md). No amendments or deferrals. |
| 3 | M4-03. Engineering | Synthetic checks passed in #72 | [Pricing](../../backend/tests/test_risk_pricing.py) and [limit tests](../../backend/tests/test_risk_limits.py) exercise stressed exits, shared exposure, daily suspension and peak loss. Extend to recorded conditions. |
| 4 | M4-04. Engineering | [Offline format implemented](M4.md#approved-offline-evidence-format). [Historical comparison failed](M4.md#review-the-saved-windows-evidence). | Verify exact publications, timing gaps and restart on both databases using invented inputs. Historical requests and fills remain untested. |
| 5 | M4-05. Engineering | [Saved replay matched on both databases](#verified-in-pr-76). | [Saved recovery probe](../../backend/tests/saved_risk_probe.py) checks every committed row against uninterrupted SQLite. [SQLite journal tests](../../backend/tests/test_risk_journal.py) also cover corruption, competing writes and stops. The [midnight probe](../../backend/tests/test_risk_boundaries_sql.py) now tests daily recovery and a later permanent stop. [Stop probes](../../backend/tests/paper_sql_probe.py) cover concurrent seals and lost commit replies. See [#74 integration](#verified-in-pr-74). |
| 6 | M4-06. Project manager and Chris | [Interim review](#m4-06-evidence-review-in-progress) | Compare results with each approved decision. Record failed or untested cases, evidence and next action before requesting separate milestone approval. |

## Verified in PR #80

The [reviewed change](https://github.com/ChrisTheITstudent/AutoTrader/pull/80#pullrequestreview-6510585815)
and [main](https://github.com/ChrisTheITstudent/AutoTrader/commit/8b1f50e14b2df3f90fc6ad87bd420c8ad0e76e78)
had the [same tree](https://github.com/ChrisTheITstudent/AutoTrader/pull/80#issuecomment-8077471072).
Backend, frontend and Compose passed on [the PR](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51853885780)
and [main](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51854255541).
The [five-trade rehearsal](M4.md#offline-rehearsal-with-five-invented-trades)
reproduced the 131 mismatches and 130 missing quote times with invented
inputs. The diagnostic log alone grants no permission. The actual
sequence of confirmations on Windows remains unknown.

## Verified in PR #79

[PR #79](https://github.com/ChrisTheITstudent/AutoTrader/pull/79) merged
as [8b373fd](https://github.com/ChrisTheITstudent/AutoTrader/commit/8b373fd367b69192f06ef9a0ad9e6314f646b3bf).
Backend, frontend and Compose passed on [the PR](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51852098530)
and [main](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51852360431).
Chris's offline review reproduced the #78 summary. All 131 unmatched
decisions recorded a later Kraken trade receipt. The archived receipt
had already exceeded its age limit in 37 cases. The separate quote
check exposed two additional discrepancies within those 131 samples.
[Full findings](M4.md#review-the-saved-windows-evidence) leave M4-04 open.

## Verified in PR #78

[PR #78](https://github.com/ChrisTheITstudent/AutoTrader/pull/78) merged
as [f4400d4](https://github.com/ChrisTheITstudent/AutoTrader/commit/f4400d4346bed578086df780fc144ac4592f3b6a).
Backend, frontend and Compose passed on [the PR](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51848354021)
and [main](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51848718802).
Chris completed the one authorised Windows observation. The saved files
reopened, but only 17 of 148 decisions matched. Another 130 archived
quote times had no corresponding decision. Keep M4-04 open.

## Verified in PR #77

[PR #77](https://github.com/ChrisTheITstudent/AutoTrader/pull/77) merged
as [469c39b](https://github.com/ChrisTheITstudent/AutoTrader/commit/469c39bdc359972996e0f83c62ae2198fa2caf10).
The [reviewed change](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51845805041)
and [main](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51846097422)
passed backend, frontend and Compose. The owner verified the finder and
reported two older summaries in eight scanned folders, no candidate or
partial sets and no scan warnings. The only complete set found in the
development workspace was synthetic. [Original request checks](M4.md#check-each-original-request-time)
still need the original inputs.

## Verified in PR #76

The [reviewed change](https://github.com/ChrisTheITstudent/AutoTrader/pull/76#pullrequestreview-6510219337)
and [main](https://github.com/ChrisTheITstudent/AutoTrader/commit/c70c4a0b9d843bb113a59e9a889299db0ef3ddfd)
had the [same tree](https://github.com/ChrisTheITstudent/AutoTrader/pull/76#issuecomment-8075895521).
All jobs passed on [the PR](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51844240660)
and [main](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51844473943).
SQLite and disposable PostgreSQL matched all 12 synthetic rows after
nine write faults. Both preserved the BTC holding and pending ETH
reservation in the manual stop case.

## Verified in PR #75

The [reviewed saved-input helper](https://github.com/ChrisTheITstudent/AutoTrader/pull/75#pullrequestreview-6510188988)
and [integrated source](https://github.com/ChrisTheITstudent/AutoTrader/commit/57b5da88cf5324646ba881887f4ac35ead902efa)
had the [same tree](https://github.com/ChrisTheITstudent/AutoTrader/pull/75#issuecomment-8075778297).
All three jobs passed on [the PR](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51843392620)
and [main](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51843657804).
A local process exited during insert 162. Two fresh processes resumed
and verified the same synthetic recording. All 1,800 SQLite entries
matched the uninterrupted reference, including fees and balances.

## Verified in PR #74

Chris approved [the reviewed revision](https://github.com/ChrisTheITstudent/AutoTrader/pull/74#pullrequestreview-6509956483).
The [integration record](https://github.com/ChrisTheITstudent/AutoTrader/pull/74#issuecomment-8075519564)
confirms the same tree on [main](https://github.com/ChrisTheITstudent/AutoTrader/commit/28d8f609dd0b612d8dc02f1d0367f1b119792454).
Backend, frontend and Compose passed on [the PR](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51837055119)
and [main](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51842062097).
PostgreSQL retained one reservation when two operators stopped a pending
fill and one purchase when commit replies were lost. Both tests confirmed
the permanent seal. All market inputs were synthetic.

## Verified in PR #73

The [reviewed change](https://github.com/ChrisTheITstudent/AutoTrader/pull/73)
and [main](https://github.com/ChrisTheITstudent/AutoTrader/commit/572b3c72565112765fbdd0e328b216c4285630b0)
had the [same tree](https://github.com/ChrisTheITstudent/AutoTrader/pull/73#issuecomment-8074428559).
Backend, frontend and Compose passed on [the PR](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51834926685)
and [main](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51835241814).
The integration check verified both M3 ledger versions, including their
stops. The new engine refused to reuse either ledger. The synthetic
midnight test passed on SQLite and PostgreSQL.

## Verified in PR #72

The [reviewed commit](https://github.com/ChrisTheITstudent/AutoTrader/commit/7daf754ff275418f1991084885abbff17ab4a0b9)
and [main after merge](https://github.com/ChrisTheITstudent/AutoTrader/commit/9b901cfd104081227334d203e266e1a061f39bee)
had the [same source tree](https://github.com/ChrisTheITstudent/AutoTrader/pull/72#issuecomment-8074121206).
Backend, frontend and Compose passed on [the PR](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51833017286)
and [main](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51833305488).

The [recovery test](../../backend/tests/paper_sql_probe.py) interrupted
a simulated purchase before the journal entry was written. Both SQLite
and disposable PostgreSQL retained the reservation and AUD 50 cash.
After restart each recorded one partial purchase, cancelled the unfilled
quantity and sold the purchased units. Both finished at AUD 49.95354058
after costs and rejected further simulation after a permanent stop.
This test used invented prices and provider decisions.

## Acceptance still required

- **M4-04 remains the priority.** The [publication tests](../../backend/tests/test_publications.py)
  pair timely and delayed events. The [database probe](../../backend/tests/publication_probe.py)
  checks a reservation, a failed write, a lost reply and a permanent
  stop. Verify identical journals on both databases. Preserve the
  original Windows files and failed result. No further observation or
  Windows command is requested.
- **Evidence quality.** Label each result by its input source. A test
  that captures and replays synthetic inputs checks the recording path.
  Historical comparison requires matching original decisions and market
  records. Neither test establishes current provider reliability. Keep
  raw evidence private and record any gaps.
- **Accounting.** Check BTC and ETH together, fees and shared liquidity,
  the full reservation before any partial fill, cancellation races and
  the worst stressed exit. A missing valuation blocks new purchases.
- **Recovery.** Carry the full event sequence through interruption and
  replay on SQLite and disposable PostgreSQL. Compare every decision,
  fee, reservation, balance and stop. Verify daily suspension and the
  peak across restarts.
  Missing midnight evidence cannot grant a fresh budget. A permanent
  stop must preserve holdings and reject further writes.
- **Integration.** Retain the M3 isolation evidence above. Check that
  each recorded loss of permission stays visible even where the same
  sample also has a receipt or venue discrepancy. The [development log](../DEVELOPMENT_LOG.md)
  records the checks completed in each increment.

## M4-06 evidence review in progress

This is an interim review of [D1 through D6](M4.md#approved-behaviour).
Engineering owns the open tests. Chris retains the milestone decision.

| Decision | Evidence so far | Open work |
|---|---|---|
| D1 | [Saved replay](../../backend/tests/test_risk_saved_replay.py) recovered a pending reservation and refused a request one millisecond after a valid sample without fees. | The 180 synthetic request instants matched. Verify each original historical request and its provider decision. |
| D2 | [Shared exposure](../../backend/tests/test_risk_pricing.py) covered both positions. [Saved orders](../../backend/tests/test_risk_saved_costs.py) shared the same conversion quote. Cancellation released the reservation one millisecond before the fill. At the fill instant it was too late. | Confirm the same accounting on original records with the applicable venue rules. |
| D3 | [Pricing checks](../../backend/tests/test_risk_pricing.py) covered adverse moves and fee rounding. On reopened evidence the simulator rejected a purchase with one uneconomic partial exit. In the passing case it checked all three sizes twice and reserved the full amount. | Check the worst partial quantity under recorded venue constraints. |
| D4 | [Midnight recovery](../../backend/tests/test_risk_boundaries_sql.py) covered a verified boundary. Reopening at three different points around Brisbane midnight preserved the suspension when only point samples existed. | Do not grant a daily reset from a recording without continuous boundary evidence. |
| D5 | A saved replay retained the AUD 57.13793117 peak while BTC was unpriced. The next verified value of AUD 49.95711438 triggered a permanent stop with the BTC still held. | Recheck on matched historical data when available. |
| D6 | Competing stops and lost replies passed on both databases in #74. A stop during a resumed purchase preserved the reservation and every committed row on SQLite. | Both databases [matched in #76](#verified-in-pr-76). Verify historical replay separately if original evidence becomes available. |

The new recovery test uses one synthetic recording and fresh ledgers
for two separate outcomes. Nine injected write failures exercise the
path to a drawdown stop. A separate case interrupts an ETH fill before
commit and loses the reply to a manual stop. Neither ledger can resume
after its stop. Compare the full journals, including every refusal, fee,
reservation and checkpoint, before accepting a result on each database.
The test covers transaction recovery. It cannot establish how a host
would recover from power loss or how a historical market behaved.

In a local SQLite check, one process exited during the first simulated
fill. A new process reopened the saved inputs and separate digest.
Recovery and verification matched all 12 rows of the uninterrupted run.
For the next sprint, automate this process exit alongside the transaction
fault tests and repeat it with different archive chunk boundaries. Keep
all inputs synthetic.

## M3 handover on 26 December

M3-01 through M3-04 are complete for the [accepted offline scope](M3_ACCEPTANCE.md#m3-decision-for-the-offline-simulator).
Chris approved the reviewed #70 revision. The merge matched the reviewed
tree. All three required jobs passed again on main. No new collector,
owner rerun or strategy qualification is needed for this handover.

- **Keep the risk visible.** [Windows #68](M3_ACCEPTANCE.md#dependence-on-one-backup)
  recorded 106 of 106 fallback selections on OKX. It was the sole
  eligible backup for 35.78% of BTC and 58.67% of ETH observations.
  [The earlier ETH failure](M3_ACCEPTANCE.md#ethusdt-outage-in-the-first-five-minutes)
  remains relevant. Engineering owns the combined outage cases.
- **Improvement.** For each limit, pair a refusal with a recovery
  condition and name the supporting evidence. Report single-source
  dependence separately from missing prices even on successful runs.
- **Next action.** Engineering supplies replay and fault evidence.
  The project manager tracks unresolved cases against D1 through D6.
  M4 closure requires separate approval.

## Sprint checkpoint on 25 December

- **Done.** Preserved original receipts and checked retained price identities
  across restarts in #53 and #54. Checked reconnection and bounded socket
  reuse in #55. Added offline checks, Windows explanations and the
  isolated comparison in #56 to #59. Reviewed the board in #60.
- **Interrupted.** [The #52 baseline](M3_ACCEPTANCE.md#interrupted-hour-and-reconnection)
  ended at the 46-minute checkpoint without a final report. The planned
  #55 run was superseded before starting. Neither receives completion credit.
- **Interrupted.** The [#60 paired attempt](M3_ACCEPTANCE.md#recovery-from-the-interrupted-paired-check-on-pr-60)
  stopped after its six-minute checkpoint. Verified recovery and
  emergency stop on separate copies of its 41 committed entries.
- **Passed.** The #61 paired 30 minutes had 900/900 observations,
  895 usable quotes, 898 aligned trades and 12 successful outage
  tests. The paper ledger reconciled all 180 entries. Both workers
  and the optional Kraken capture exited successfully.
- **Interrupted.** The separate #61 hour stopped after the 39-minute
  checkpoint when the workspace blocked a BTC Markets request.
  Retain the partial evidence separately. It cannot establish provider
  failure or an uninterrupted pass.
- **Passed.** The #63 Windows owner check collected 900/900 observations.
  It recorded 897 usable AUD quotes (736 Kraken, 161 Independent Reserve),
  900 aligned trades and 12/12 successful outage tests. The strict
  reviewer found no flags. No further owner test is requested.
- **Blocked.** The standalone retry on frozen #61 stopped after one
  minute when this workspace blocked BTC Markets again. Both partial
  files failed review. The 42 shadow samples and the earlier
  39-minute attempt cannot be combined.
- **Interrupted.** The [#66 diagnostic](M3_ACCEPTANCE.md#interrupted-diagnostic-on-pr-66)
  stopped when the workspace blocked CoinJar. The minute-six checkpoint
  covered 181 observations. The secondary journal held 206. There was
  no final report or recorded exit. No collector remains from this run.
- **Passed.** [Windows #68](M3_ACCEPTANCE.md#windows-developer-hour-on-pr-68)
  reported 1,800/1,800 samples in one hour, 1,796 usable AUD quotes,
  1,800 aligned trades, 24/24 exercises and no open gap. The #69
  offline review found no weak period or inconsistent totals.
- **Carry forward.** Engineering will report single-backup exposure
  alongside gaps. On #68, OKX alone was eligible for 58.67% of ETH
  observations. The [offline loss scenarios](M3_ACCEPTANCE.md#simultaneous-loss-of-the-primary-and-okx)
  checked the selection and recovery rules. Real simultaneous outages
  remain a risk. Preserve all vetoes and earlier failures.
- **Decision at this checkpoint.** Chris retained closure authority.
  See the 26 December handover above for the outcome. Further material
  risk design and provider changes still need separate approval.

## How we judge the evidence

- [Windows #46](M3_ACCEPTANCE.md#windows-owner-evidence-on-pr-46) collected 900 of 900 checks after #37 missed three. Record missed checks separately from expired prices. Report weak five-minute intervals even when the overall test passes.
- Apply [all market checks](M2_ACCEPTANCE.md). Combined usable AUD quotes must exceed 95%. Recent aligned trades must reach at least 95%. Report Kraken and backup coverage separately. Never substitute a quote for a trade or combine separate intervals.
- Apply [all paper checks](M3_ACCEPTANCE.md). Verify 180 scheduled decisions, pause after 61, rollback at 121, recovery and AUD 46.14029420 ending cash with no holdings. This is a cost exercise.

## Working agreement

- At session start, the project manager checks this board against [progress](PROGRESS.md) and the [development log](../DEVELOPMENT_LOG.md). Keep one acceptance item as the main priority. Progress independent work while tests run.
- After each result, update the evidence link and status. At the end of a work session, record the next action. Carry unresolved items forward with an owner and a reason. End the sprint with a decision and one improvement for the next cycle.
- Keep [Kraken timing](M3_KRAKEN_OBSERVATION.md) and [additional trade comparisons](M3_REFERENCE_OBSERVATION.md) observational. The first trade comparison timed out. The complete second trial had just one Gate-only ETH match in 900 samples. Defer new experiments unless they address a named blocker. No live execution, active learning, new costs or changes to provider qualification or risk limits.
- Follow the [development protocol](../../CONTRIBUTING.md). Review each change, check the unchanged commit and base, require all three automated checks and verify main after merging. Chris retains all consequential approvals and milestone closure.
