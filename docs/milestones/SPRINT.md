# AutoTrader sprint board

**M4 sprint 1 | 26 to 31 December 2026, Brisbane | Design review**

## Sprint goal

Give Chris a testable proposal for independent risk checks before any
simulated order can increase exposure. Keep the current AUD 50 offline
simulator, provider qualifications and all existing limits unchanged.
The sprint window is for planning. A date cannot grant approval.

| Priority | Work and owner | State | Evidence to finish |
|---|---|---|---|
| 1 | M4-01. Engineering | Done | [Baseline](M4.md#existing-evidence-and-remaining-work) maps settlement, valuation and recovery. Five new cases cover exposure, fees and remaining cash. |
| 2 | M4-02. Project manager and Chris | Awaiting owner decision | [Review D1 through D6](M4.md#what-would-change). Record accepted, amended and deferred decisions against the reviewed revision. |
| 3 | M4-03. Engineering | Test plan prepared | [Boundary, fault and restart cases](M4.md#verification-plan-after-approval) specify expected refusals and recovery. Implementation tests await design approval. |
| 4 | M4-04. Engineering | Blocked on M4-02 | After approval, implement only the agreed offline scope in reviewed increments. Prove no bypass through old ledgers, dashboard settings or missing evidence. |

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
- **Next decision.** Chris reviews the risk proposal. The project manager
  will record the decision, retain unresolved issues and review progress
  at the next checkpoint. M4 closure requires separate approval.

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
  See the 26 December handover above for the outcome. Material risk
  design and provider changes still need separate approval.

## How we judge the evidence

- [Windows #46](M3_ACCEPTANCE.md#windows-owner-evidence-on-pr-46) collected 900 of 900 checks after #37 missed three. Record missed checks separately from expired prices. Report weak five-minute intervals even when the overall test passes.
- Apply [all market checks](M2_ACCEPTANCE.md). Combined usable AUD quotes must exceed 95%. Recent aligned trades must reach at least 95%. Report Kraken and backup coverage separately. Never substitute a quote for a trade or combine separate intervals.
- Apply [all paper checks](M3_ACCEPTANCE.md). Verify 180 scheduled decisions, pause after 61, rollback at 121, recovery and AUD 46.14029420 ending cash with no holdings. This is a cost exercise.

## Working agreement

- At session start, the project manager checks this board against [progress](PROGRESS.md) and the [development log](../DEVELOPMENT_LOG.md). Keep one acceptance item as the main priority. Progress independent work while tests run.
- After each result, update the evidence link and status. At the end of a work session, record the next action. Carry unresolved items forward with an owner and a reason. End the sprint with a decision and one improvement for the next cycle.
- Keep [Kraken timing](M3_KRAKEN_OBSERVATION.md) and [additional trade comparisons](M3_REFERENCE_OBSERVATION.md) observational. The first trade comparison timed out. The complete second trial had just one Gate-only ETH match in 900 samples. Defer new experiments unless they address a named blocker. No live execution, active learning, new costs or changes to provider qualification or risk limits.
- Follow the [development protocol](../../CONTRIBUTING.md). Review each change, check the unchanged commit and base, require all three automated checks and verify main after merging. Chris retains all consequential approvals and milestone closure.
