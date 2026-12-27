# Milestones

See the [current sprint board](SPRINT.md) for priorities, owners and evidence still needed.

| ID | Milestone | Status |
|---|---|---|
| M0 | Requirements and architecture | Baseline documented |
| M1 | Repository and development environment | Complete; PR #1 merged and owner runtime verified |
| M2 | Market data infrastructure | Complete for BTCUSDT and ETHUSDT with indicative AUD. [Windows acceptance](M2_ACCEPTANCE.md) passed after #16 |
| M3 | Paper trading engine | [Complete for offline simulation](M3_ACCEPTANCE.md#m3-decision-for-the-offline-simulator). Owner-approved PR #70 merged and main verified on 26 December 2026. Prior failures and single-provider dependence remain documented. |
| M4 | Independent risk management | [Complete for synthetic offline simulation](M4_ACCEPTANCE.md#m4-decision-for-the-offline-simulator). [Owner-approved PR #84 merged and main verified](SPRINT.md#m4-handover-on-26-december) on 26 December 2026. [D1 through D6](M4_ACCEPTANCE.md#synthetic-results-through-pr-82) and [recovery tests](M4_ACCEPTANCE.md#recovery-evidence) verified with AUD 50. [Historical comparison failed](M4_ACCEPTANCE.md#historical-result-and-decision). Historical requests and fills remain unverified. No new collection authorised. |
| M5 | Influence registry | [Complete for the synthetic offline registry](M5_ACCEPTANCE.md#decision-for-the-synthetic-offline-registry). [Owner-approved PR #88 merged and main verified](SPRINT.md#verified-in-pr-88) on 27 December 2026. [Sprint 1](SPRINT.md#verified-in-pr-85) and [sprint 2](SPRINT.md#verified-in-pr-86) verified 14 calculations across seven families, overlapping inputs and both replay formats. [Sprint 3](SPRINT.md#sprint-3-results) covered sampling intervals, outage recovery and evidence completeness. No activation, signal weights, execution or learning. |
| M6 | Backtesting engine | [Complete for synthetic offline backtesting only](M6_ACCEPTANCE.md#decision-for-synthetic-offline-backtesting). [Owner-approved PR #90 merged and main verified](SPRINT.md#verified-in-pr-90) on 27 December 2026. [Synthetic experiments](M6.md) cover chronological replay, risk decisions, AUD 50 accounting, costs, comparisons and reproducibility. No historical, continuous, strategy or live validation. All existing restrictions remain in force. |
| M7 | Trading strategies and benchmarks | [Complete for synthetic offline strategy comparisons only](M7_ACCEPTANCE.md#decision-for-synthetic-offline-strategy-comparisons). [Owner-approved PR #92 merged and main verified](SPRINT.md#verified-in-pr-92) on 27 December 2026. [Two fixed rules and three benchmarks](M7.md) compared under baseline and higher costs. Both rules lost more than they gained on the closed holdout trades. Keep AUD 50 simulated capital and all restrictions. No activation or autonomous learning. |
| M8 | Machine learning engine | [Complete for synthetic offline experiments only](M8_ACCEPTANCE.md#decision-for-synthetic-offline-machine-learning). [PR #94 merged and main verified](SPRINT.md#verified-in-pr-94) on 27 December 2026. The simple success rate beat the challenger on probability error. No deployment or autonomous learning. |
| M9 | Autonomous optimisation | [Complete for synthetic offline optimisation only](M9_ACCEPTANCE.md#decision-for-synthetic-offline-optimisation). [PR #96 merged and verified](SPRINT.md#verified-in-pr-96) on 27 December 2026. The [fixed search](M9.md) retained the reference. No model promotion, ongoing service, execution or qualification credit. |
| M10 | Customisable dashboard | [Complete for the synthetic offline dashboard only on owner-approved merge](M10_ACCEPTANCE.md#decision-for-the-synthetic-offline-dashboard). [Six synchronised replays and a separate learning study](M10.md) use independent records. The [M13 example](../USER_GUIDE.md#how-i-would-use-this-in-m13) earns no credit. No service activation, orders or training. |
| M11 | Reliability and security | Not started |
| M12 | Multi-market expansion | Not started |
| M13 | Extended autonomous paper trading | Not started. [30 learning days first](../requirements/M0.md#simulation-accounts-and-qualification), then at least 60 separate paper days and 500 legitimate trades per frozen candidate. No synthetic credit. |
| M14 | Controlled live deployment | Not approved |
| M15 | Continuous optimisation | Not started |

M1 exit: private remote repository, documented baseline, verified owner runtime, first application running, PostgreSQL Compose smoke test, reviewed PR with required checks passing, dependency lock/scan and development log. Do not mark M1 complete until verified. No live trading.
