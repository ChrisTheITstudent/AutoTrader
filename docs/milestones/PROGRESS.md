# Milestones

See the [current sprint board](SPRINT.md) for priorities, owners and evidence still needed.

| ID | Milestone | Status |
|---|---|---|
| M0 | Requirements and architecture | Baseline documented |
| M1 | Repository and development environment | Complete; PR #1 merged and owner runtime verified |
| M2 | Market data infrastructure | Complete for BTCUSDT and ETHUSDT with indicative AUD. [Windows acceptance](M2_ACCEPTANCE.md) passed after #16 |
| M3 | Paper trading engine | [Complete for offline simulation](M3_ACCEPTANCE.md#m3-decision-for-the-offline-simulator). Owner-approved PR #70 merged and main verified on 26 December 2026. Prior failures and single-provider dependence remain documented. |
| M4 | Independent risk management | Open. Chris approved [D1 through D6](M4.md#approved-behaviour) and the [version 2 format](M4.md#approved-offline-evidence-format) for offline simulation only. [#81 verified synthetic replay](SPRINT.md#verified-in-pr-81) on SQLite and PostgreSQL. [SQLite and PostgreSQL recovered from 19 writer exits each](SPRINT.md#process-recovery-on-synthetic-inputs). [Recovery audit](M4_ACCEPTANCE.md#recovery-evidence) covers server faults and simulated loss of power. The [Windows comparison failed](M4.md#review-the-saved-windows-evidence). Historical requests and fills remain untested. No further public data collection is authorised. [Review](SPRINT.md#m4-06-evidence-review-in-progress) continues. Closure requires separate owner approval. |
| M5 | Influence registry | Not started |
| M6 | Backtesting engine | Not started |
| M7 | Trading strategies and benchmarks | Not started |
| M8 | Machine learning engine | Not started |
| M9 | Autonomous optimisation | Not started |
| M10 | Customisable dashboard | Not started. [Practice dashboard](../USER_GUIDE.md) and [profit reports](M3_PROFIT.md) available as previews. |
| M11 | Reliability and security | Not started |
| M12 | Multi-market expansion | Not started |
| M13 | Extended autonomous paper trading | Not started |
| M14 | Controlled live deployment | Not approved |
| M15 | Continuous optimisation | Not started |

M1 exit: private remote repository, documented baseline, verified owner runtime, first application running, PostgreSQL Compose smoke test, reviewed PR with required checks passing, dependency lock/scan and development log. Do not mark M1 complete until verified. No live trading.
