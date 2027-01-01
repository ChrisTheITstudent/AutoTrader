# Paired publication and fixed entry windows

Development code for simulation only. No change to release or restart authority.

## Publication

The verification marker names the last published event. A database commit
can succeed before marker replacement fails. A reader must not treat a
committed but unpublished row as a confirmed result.

The paired writer takes a separate byte lock before starting the ledger
transaction and releases it after verifying the replacement marker. A
missed admission deadline or failed write retires the writer. A failed
replacement is never retried. The reader defers on contention, releases
the lock before reading the database and checks the marker again afterwards.
The dashboard withholds results until its last verified marker is current.
The lock coordinates these applications only. External interference can
still cause a controlled stop. Error reports use fixed labels and recognised
numeric codes. They do not identify the process responsible.

## Entry patterns

The four fixed strategies sample five distinct observed net sale prices
across the selected forecast period. The shortest period uses eight seconds
of history because regular quotes arrive two seconds apart. Use the nearest
price at the start and at each quarter, with an earlier tie break. Reject
a distance of two seconds or more, repeated points or missing history.
Always use the current price for the last point. Gaps invalidate unfinished
patterns and forecasts. Completed scores remain.

The controls and model features still use adjacent quotes. Fixed entries
still require eight scored forecasts and a current net forecast above
ten basis points on the selected market. Adaptive also requires a second
eligible horizon and accounts for recent errors. A signal creates no
guarantee of a fill. Existing cost, deadline and risk rules apply. A loss
trigger requests an exit. The eventual loss may exceed the allowance.

## Verification

Synthetic tests cover the independent processes, a failed commit, a
denied replacement, stale snapshots, gaps, timing, fees and loss controls.
The standalone process test uses temporary files. Native Windows sharing
and sustained operation require separate verification.
