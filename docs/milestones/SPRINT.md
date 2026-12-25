# AutoTrader sprint board

**M3 sprint 1 | 25 to 31 December 2026, Brisbane | M3 open**

This is a planning window. At the next working session after the window, review incomplete items before starting the next sprint. It creates no automatic deadline for accepting M3.

## Sprint goal

Decide whether the AUD 50 paper simulation and its corrected market feeds are ready for Chris to review for M3 closure.

## Work in priority order

| Priority | Work and owner | State | Evidence needed to finish |
|---|---|---|---|
| 1 | M3-01. Compare uninterrupted runs. Engineering | In progress | Review the paired 30-minute Linux run on #60 and a separate uninterrupted hour on the corrected code. Reconcile each report with its journal, exits, timing, archives and every simulated outage. Record failures and any gaps still open at the end. |
| 2 | M3-02. Assess remaining exposure. Project manager and engineering | Next | Revisit the [failed ETH backup test](M3_ACCEPTANCE.md#one-uninterrupted-hour-on-pr-46), earlier AUD price disagreement and simultaneous quote gaps. Record which conditions recurred, which remain untested and how the system responded. A later quiet period cannot resolve a prior failure on its own. |
| 3 | M3-03. Verify the candidate on Windows. Engineering and Chris | Waiting for candidate | Pin one reviewed main revision with the fixes. Follow the [Windows procedure](M3_ACCEPTANCE.md#windows-verification-after-merge). Check stop controls, both worker exits, journal, memory use, timing and review flags. Keep raw records private. |
| 4 | M3-04. Prepare the decision. Project manager prepares and Chris decides | Waiting on M3-01 to M3-03 | Link results and unresolved risks to the exact revisions tested. Recommend either keeping M3 open with a specific next step or requesting explicit approval for a closing pull request. |

## Sprint checkpoint on 25 December

- **Done.** Preserved original receipts and checked retained price identities
  across restarts in #53 and #54. Checked reconnection and bounded socket
  reuse in #55. Added offline checks, Windows explanations and the
  isolated comparison in #56 to #59. Reviewed the board in #60.
- **Interrupted.** [The #52 baseline](M3_ACCEPTANCE.md#interrupted-hour-and-reconnection)
  ended at the 46-minute checkpoint without a final report. The planned
  #55 run was superseded before starting. Neither receives completion credit.
- **In progress.** The market and simulated ledger check started from
  [reviewed #60](https://github.com/ChrisTheITstudent/AutoTrader/commit/f5483bdb99ca219a50903000dc5d4fefa2a0c0bf).
  The extended check uses a separate directory after the paired workers
  finish and their evidence reconciles. Do not pool samples.
- **Next decision.** Engineering will compare final records and failed
  gates, then the project manager will check residual risks and advise
  whether to prepare one current Windows check. No owner action yet.

## How we judge the evidence

- [Windows #46](M3_ACCEPTANCE.md#windows-owner-evidence-on-pr-46) collected 900 of 900 checks after #37 missed three. Record missed checks separately from expired prices. Report weak five-minute intervals even when the overall test passes.
- Apply [all market checks](M2_ACCEPTANCE.md). Combined usable AUD quotes must exceed 95%. Recent aligned trades must reach at least 95%. Report Kraken and backup coverage separately. Never substitute a quote for a trade or combine separate intervals.
- Apply [all paper checks](M3_ACCEPTANCE.md). Verify 180 scheduled decisions, pause after 61, rollback at 121, recovery and AUD 46.14029420 ending cash with no holdings. This is a cost exercise.

## Working agreement

- At session start, the project manager checks this board against [progress](PROGRESS.md) and the [development log](../DEVELOPMENT_LOG.md). Keep one acceptance item as the main priority. Progress independent work while tests run.
- After each result, update the evidence link and status. At the end of a work session, record the next action. Carry unresolved items forward with an owner and a reason. End the sprint with a decision and one improvement for the next cycle.
- Keep [Kraken timing](M3_KRAKEN_OBSERVATION.md) and [additional trade comparisons](M3_REFERENCE_OBSERVATION.md) observational. The first trade comparison timed out. Review the separate retry when it finishes. Defer new experiments unless they address a named blocker. No live execution, active learning, new costs or changes to provider qualification or risk limits.
- Follow the [development protocol](../../CONTRIBUTING.md). Review each change, check the unchanged commit and base, require all three automated checks and verify main after merging. Chris retains all consequential approvals and milestone closure.
