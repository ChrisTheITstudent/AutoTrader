# Milestones

See the [current sprint board](SPRINT.md) for priorities, owners and evidence still needed.

| ID | Milestone | Status |
|---|---|---|
| M0 | Requirements and architecture | Baseline documented |
| M1 | Repository and development environment | Complete; PR #1 merged and owner runtime verified |
| M2 | Market data infrastructure | Complete for BTCUSDT and ETHUSDT with indicative AUD. [Windows acceptance](M2_ACCEPTANCE.md) passed after #16 |
| M3 | Paper trading engine | [Open](M3.md). [Paired Linux #61](M3_ACCEPTANCE.md#paired-linux-evidence-on-pr-61) and [Windows #63](SPRINT.md#sprint-checkpoint-on-25-december) passed. Windows recorded 900/900 checks, 897 usable quotes, 900 aligned trades, 12/12 drills and no flags. No owner rerun needed. The workspace blocked BTC Markets twice and [interrupted #66 at CoinJar](M3_ACCEPTANCE.md#interrupted-diagnostic-on-pr-66). [Provider review](M3_ACCEPTANCE.md#provider-risk-review-after-pr-64) recorded. A complete hour on the frozen application, reassessment and explicit owner approval remain outstanding. |
| M4 | Independent risk management | Not started |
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
