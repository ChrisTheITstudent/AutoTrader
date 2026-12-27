# Reading the paper profit widget

In the [M10 dashboard](M10.md), open **Profit lab**. This standalone
calculator is separate from the account tabs and their qualification
counters. Use [the included practice file](../examples/practice-profit.json)
for M10. A dashboard export cannot be imported as a profit report.
The historical procedures below describe earlier tools and do not
authorise new collection or historical revalidation.

Select **Calculator**, then All, Minute, Hour or Week. The separate
[Compare markets](../USER_GUIDE.md#compare-markets) view uses invented
test quantities. Its round-trip costs do not feed into actuals,
projections or the calculator. Switching tools keeps your inputs
until you reload.
The browser remembers visibility and period. It keeps reports and estimates
in memory only. No broker data, order submission or change to learning is
involved. The panel works even if the market API is offline.

| Measure | Interpretation |
| --- | --- |
| Actual | Change in cumulative realised AUD at the replay clock, after the costs already posted to closed positions. Windows exclude the left boundary and include the end. Unavailable until a complete interval exists. Open positions may carry material losses. |
| Potential | Enter hypothetical weekly gross P&L and nonnegative total costs in AUD. Gross minus costs is a scenario, with no assumption about likelihood. Avoid subtracting any costs already embedded in the gross input. |
| Projected | A constant pace using the last eight complete seven-day periods in a single verified replay. Requires zero inventory at every weekly boundary. Includes idle time. No compounding, probability model or guarantee. This descriptive baseline can reflect sparse, simulated or in-sample activity. It does not approve a strategy. |
| Personal goal | AUD 5,000 net per seven days, equivalent to 29.7619 per hour or 0.4960 per minute over 24/7 activity. No effect on execution. |

The eight-week display minimum is a reporting choice. No change to any
qualification gates. A weekly rate is spread across 168 hours or 10,080
minutes. Actual results always use their own measured windows. The clock
runs from the first planned decision to the last ledger event. A stale or
inactive strategy may have no recent results. Check the replay end date.

## Load a local report

Use the backend project environment. Choose a new private path under logs.
For the standard synthetic owner exercise, supply its existing ledger.

```powershell
python -m scripts.profit_report "PATH_TO_OWNER_RUN/ledger/paper.db" logs/drill-profit.json
```

The exporter regenerates the standard plan and checks the existing ledger
in SQLite read-only mode. No new paced run is needed. The fixture has
180 decisions and closes flat at AUD 46.14029420. Its last full minute
realised -0.12865686. Longer periods are unavailable. This exercise measures
costs and accounting, with no evidence of strategy returns.

For a completed historical replay, reuse the original inputs in order,
including the same --exchange-info argument where applicable.

```powershell
python -m scripts.paper_history verify logs/paper.db plan.json BTC.atmarket ETH.atmarket --profit-report logs/profit.json
```

Select **Open local report** and choose the exported JSON. Use only your
own trusted exports. The browser validates shape and intervals but cannot
authenticate a file. Verification precedes export. Stopped, incomplete
or mismatched ledgers cannot be used. No account credentials, orders,
raw journal or positions are included in the exported amounts.
