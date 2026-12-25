# AutoTrader sprint board

**M3 sprint 1 | 25 to 31 December 2026, Brisbane | M3 open**

This is a planning window. At the next working session after the window, review incomplete items before starting the next sprint. It creates no automatic deadline for accepting M3.

## Sprint goal

Decide whether the AUD 50 paper simulation and its corrected market feeds are ready for Chris to review for M3 closure.

## Work in priority order

| Priority | Work and owner | State | Evidence needed to finish |
|---|---|---|---|
| 1 | M3-01. Compare uninterrupted runs. Engineering | [Windows developer hour started on #68](M3_DEVELOPER_HOUR.md#check-a-shared-summary), awaiting result | The [paired Linux check](M3_ACCEPTANCE.md#paired-linux-evidence-on-pr-61) passed. Review a separate uninterrupted hour on the same frozen #61 application. Reconcile each report with its journal, exits, timing, archives and every simulated outage. Record failures and any gaps still open at the end. |
| 2 | M3-02. Assess remaining exposure. Project manager and engineering | [Initial review recorded](M3_ACCEPTANCE.md#provider-risk-review-after-pr-64) | Check the next full hour against the [failed ETH backup test](M3_ACCEPTANCE.md#one-uninterrupted-hour-on-pr-46), earlier AUD price disagreement and simultaneous quote gaps. Record which conditions recurred, which remain untested and how the system responded. A later quiet period cannot resolve a prior failure on its own. |
| 3 | M3-03. Verify the candidate on Windows. Engineering and Chris | Passed on #63 | The owner summary passed strict review with no flags. No Windows rerun is needed. |
| 4 | M3-04. Prepare the decision. Project manager prepares and Chris decides | Waiting on M3-01 and M3-02 | Link results and unresolved risks to the exact revisions tested. Recommend either keeping M3 open with a specific next step or requesting explicit approval for a closing pull request. |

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
- **Started.** The Windows console showed successful BTC Markets and
  CoinJar startup checks and announced the developer hour. This is
  separate from #63. No final report was available at this checkpoint.
  Preserve the #68 checkout and do not start another collector.
- **Next decision.** Check the shared summary against the original
  #68 merge revision. Keep failures and partial evidence separate.
  Use the [exposure summary](M3_DEVELOPER_HOUR.md#interpreting-the-exposure-summary)
  to compare weak intervals and ETH backup reliance with prior results.
  Preserve Windows #63. Chris retains milestone approval.

## How we judge the evidence

- [Windows #46](M3_ACCEPTANCE.md#windows-owner-evidence-on-pr-46) collected 900 of 900 checks after #37 missed three. Record missed checks separately from expired prices. Report weak five-minute intervals even when the overall test passes.
- Apply [all market checks](M2_ACCEPTANCE.md). Combined usable AUD quotes must exceed 95%. Recent aligned trades must reach at least 95%. Report Kraken and backup coverage separately. Never substitute a quote for a trade or combine separate intervals.
- Apply [all paper checks](M3_ACCEPTANCE.md). Verify 180 scheduled decisions, pause after 61, rollback at 121, recovery and AUD 46.14029420 ending cash with no holdings. This is a cost exercise.

## Questions for the M4 handover

Planning only. M4 has not started. The [M0 paper limits](../requirements/M0.md)
remain provisional. Preserve the [current simulation guards](M3.md)
and [independence of risk decisions](../architecture/M0.md). Chris
retains authority over material design changes and milestone closure.

| Decision still open | Evidence to prepare before implementation |
|---|---|
| How should a possible loss be measured after fees and the cost of selling? | Test the exact limit and one price increment either side. Include a partially filled order, an exchange minimum and missing exit prices. |
| How much of the shared AUD 50 is committed when two orders overlap? | Check both symbols together. Include orders awaiting cancellation and a fill arriving during cancellation. Count cash and holdings once. |
| When does the daily loss counter reset? | Specify the time zone and day boundary. Replay a restart and duplicated events on both sides of the boundary. |
| Which prior portfolio value defines a fall from peak value? | Compare cash and holdings valued at available selling prices. Test missing prices and recovery without silently resetting the peak. |
| What should happen to existing holdings after an emergency stop? | Distinguish blocking new exposure from cancelling pending orders. Verify saved stop state, restart and recorded reasons. No automatic sale is authorised. |

The personal profit goal remains a display comparison. A model or a
dashboard change must never raise or bypass a hard limit.

## Working agreement

- At session start, the project manager checks this board against [progress](PROGRESS.md) and the [development log](../DEVELOPMENT_LOG.md). Keep one acceptance item as the main priority. Progress independent work while tests run.
- After each result, update the evidence link and status. At the end of a work session, record the next action. Carry unresolved items forward with an owner and a reason. End the sprint with a decision and one improvement for the next cycle.
- Keep [Kraken timing](M3_KRAKEN_OBSERVATION.md) and [additional trade comparisons](M3_REFERENCE_OBSERVATION.md) observational. The first trade comparison timed out. The complete second trial had just one Gate-only ETH match in 900 samples. Defer new experiments unless they address a named blocker. No live execution, active learning, new costs or changes to provider qualification or risk limits.
- Follow the [development protocol](../../CONTRIBUTING.md). Review each change, check the unchanged commit and base, require all three automated checks and verify main after merging. Chris retains all consequential approvals and milestone closure.
