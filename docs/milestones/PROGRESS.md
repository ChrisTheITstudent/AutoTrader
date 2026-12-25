# Milestones

See the [current sprint board](SPRINT.md) for priorities, owners and evidence still needed.

| ID | Milestone | Status |
|---|---|---|
| M0 | Requirements and architecture | Baseline documented |
| M1 | Repository and development environment | Complete; PR #1 merged and owner runtime verified |
| M2 | Market data infrastructure | Complete for BTCUSDT and ETHUSDT with indicative AUD. [Windows acceptance](M2_ACCEPTANCE.md) passed after #16 |
| M3 | Paper trading engine | [Complete for offline simulation](M3_ACCEPTANCE.md#m3-decision-for-the-offline-simulator). Owner-approved PR #70 merged and main verified on 26 December 2026. Prior failures and single-provider dependence remain documented. |
| M4 | Independent risk management | Open. Chris approved D1 through D6 in [the #71 design](https://github.com/ChrisTheITstudent/AutoTrader/blob/362469b99f73758c27bcc5cca38537f8d80d4863/docs/milestones/M4.md) on 26 December 2026 for offline simulation only. [#72 merged and main verified](SPRINT.md#verified-in-pr-72). A synthetic partial fill recovered on SQLite and PostgreSQL. [#73 merged and main verified](SPRINT.md#verified-in-pr-73). [#74 verified competing stops on both databases](SPRINT.md#verified-in-pr-74). [#75 verified private retention and recovery on synthetic data](SPRINT.md#verified-in-pr-75). [D1 through D6 review](SPRINT.md#m4-06-evidence-review-in-progress) in progress. [#76 matched saved recovery on SQLite and PostgreSQL](SPRINT.md#verified-in-pr-76). [Historical request checks](M4.md#check-each-original-request-time) await original inputs. The [#78 Windows files](M4.md#one-windows-observation) reopened. Strict historical comparison failed. [#79 reproduced the result](SPRINT.md#verified-in-pr-79). [#80 reproduced the discrepancies with invented inputs](SPRINT.md#verified-in-pr-80). Chris approved the [new evidence format](M4.md#approved-offline-evidence-format) for offline simulation only. No further public data collection is authorised. Closure requires separate approval. |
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
