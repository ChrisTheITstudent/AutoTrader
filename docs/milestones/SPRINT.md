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
M4 remains open. No live or real-money execution, autonomous learning,
provider changes or new spending are authorised.

| Priority | Work and owner | State | Evidence to finish |
|---|---|---|---|
| 1 | M4-01. Engineering | Done | [Baseline](M4.md#existing-evidence-and-remaining-work) maps settlement, valuation and recovery. Five new cases cover exposure, fees and remaining cash. |
| 2 | M4-02. Project manager and Chris | Approved | [D1 through D6 as reviewed](https://github.com/ChrisTheITstudent/AutoTrader/blob/362469b99f73758c27bcc5cca38537f8d80d4863/docs/milestones/M4.md). No amendments or deferrals. |
| 3 | M4-03. Engineering | Synthetic checks passed in #72 | [Pricing](../../backend/tests/test_risk_pricing.py) and [limit tests](../../backend/tests/test_risk_limits.py) exercise stressed exits, shared exposure, daily suspension and peak loss. Extend to recorded conditions. |
| 4 | M4-04. Engineering | Synthetic comparison and dual outage tested | The [engine tests](../../backend/tests/test_risk_engine.py) and [event ordering tests](../../backend/tests/test_risk_edges.py) cover decision and fill checks, refusal without fees, delayed fills, daily limits and stops. [Provider tests](../../backend/tests/test_risk_recording.py) now capture the feed decisions directly. [Offline comparison](M4.md#compare-saved-evidence-offline) identifies receipt and venue differences. Original paired historical evidence is still missing. |
| 5 | M4-05. Engineering | Competing stops tested locally on SQLite | [SQLite journal tests](../../backend/tests/test_risk_journal.py) also cover corruption, competing writes and stops. The [midnight probe](../../backend/tests/test_risk_boundaries_sql.py) now tests daily recovery and a later permanent stop. [Stop probes](../../backend/tests/paper_sql_probe.py) cover concurrent seals and lost commit replies. Confirm both in disposable PostgreSQL CI. |
| 6 | M4-06. Project manager and Chris | Open | Compare results with each approved decision. Record failed or untested cases, evidence and next action before requesting separate milestone approval. |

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

- **Next priority for engineering, M4-04.** Compare [recorded decisions](M4.md#how-recorded-decisions-are-checked)
  with matching historical data. [Windows #68 cannot supply this pair](M4.md#why-the-earlier-windows-hour-cannot-be-reused).
  Use original simultaneous evidence if available. Otherwise document
  how to preserve both inputs together for a future authorised run.
  Do not start a collector or infer eligibility from an archive.
  The [comparison tests](../../backend/tests/test_review_risk_recording.py)
  and [simultaneous outages](../../backend/tests/test_risk_recorded_outages.py)
  use invented data. They cannot establish historical reliability.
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
