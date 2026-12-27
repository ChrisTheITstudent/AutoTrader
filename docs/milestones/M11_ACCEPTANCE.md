# M11 acceptance review

## Decision for synthetic offline reliability and security

**M11 closes only after Chris approves the reviewed closing commit and
it merges.** The [owner protocol](../../CONTRIBUTING.md) applies.
This decision covers authenticated local diagnostics, audit integrity,
synthetic restoration and interrupted service checks. It grants no
permission for remote access, production deployment, collection, trading,
autonomous learning, continuous optimisation or a later milestone.

## What Chris can check

[Open Local system](../USER_GUIDE.md#check-the-local-services) in a
fresh practice checkout. It starts locked. After the temporary code
is accepted, **Verified · Offline** refers to the last local service
check. Expect zero feed workers and AUD 50 configured. Lock the view
to clear the browser's copy. A backend restart invalidates the earlier
code and records a new startup. Neither action resets a trading stop.

[Accounts and Profit lab](../USER_GUIDE.md#check-the-screen) remain
available independently. Time spent using them earns no learning
or qualification credit. No commands, Windows session or disclosure
of a code are needed for the milestone decision.

## Evidence against the sprint

The [sprint](SPRINT.md#sprint-goal) addresses the four items carried
forward in the [M2 review](M2_ACCEPTANCE.md), within the approved
synthetic scope. See [operator instructions and limits](M11.md).

| Area | Demonstrated | Limits |
|---|---|---|
| M11-01. Access | [API tests](../../backend/tests/test_local_diagnostics.py) check refusal, rotation, timeout, local boundaries, private responses, no collection and no order route. Compose checks unauthenticated refusals at both ports and authorised reads directly and through the proxy. | One trusted computer and one temporary reader code. No individual user accounts, public hosting, remote or production authentication. Locking a page does not revoke someone else's copy. |
| M11-02. Audit | [Audit tests](../../backend/tests/test_audit_chain.py) cover changes, gaps, rollback, mismatched checkpoints, transaction failure, concurrent SQLite connections and unsealed legacy records. PostgreSQL exercises six concurrent submissions through one engine. | In-process serialisation applies on that engine. A digest alone cannot detect a valid, fully substituted database after a restart. Keep independent trusted evidence. |
| M11-03. Restoration | [Recovery tests](../../backend/tests/test_recovery_drill.py) exercise committed SQLite write-ahead records, source unavailability, damaged and stale copies, interruption, contention, existing destinations and repeated read-only verification. | Disposable files with paused writers and a receipt held in memory outside the backup. No production or remote backup service, PostgreSQL backup restore, machine outage or physical power test. |
| M11-04. Monitoring | [Frontend checks](../../frontend/src/diagnostics.test.tsx) and Chromium cover invalid data, disconnect, stall, recovery, expiry, visibility, symbol changes, stale results and separation from offline accounts. Database contention returns a refusal and a later read recovers. | The five-second browser timeout hides the result. It cannot end a running database job or establish market coverage. |
| M11-05. Handover | Updated the user, security, architecture and technical guides and changed screenshots. [M13 tracking and charts](M13_MONITORING.md) specify all tabs, dated values, real-time updates, equity and trade markers, missing periods, restart and qualification rules. | Future design only. No live monitor or trial has started. Windows first use is unverified. |
| M11-06. Review | Implementation review, checks and merge evidence below. The closing PR records its separate review and CI. | Only Chris can authorise milestone closure. |

## Recovery outcome

The [drill](../../backend/scripts/recovery_drill.py) restored three
databases and two synthetic archives into a new location. Both restored
simulations retained their emergency stops. Each
had AUD 40.98199100 in cash and 0.06 synthetic BTC open. The two
rejected resume attempts did not repeat a fill or release a stop.
The risk record preserved cancellation of a pending exit. The audit
journal verified two events against its original checkpoint.

This result confirms the restored state. It gives no evidence of profitability. Retain the original
historical evidence, [failed M4 comparison](M4_ACCEPTANCE.md#historical-result-and-decision),
[M7 losses](M7_ACCEPTANCE.md#what-the-tests-showed) and the
[M9 decision](M9_ACCEPTANCE.md).

## Implementation and checks

- [PR #99](https://github.com/ChrisTheITstudent/AutoTrader/pull/99)
  at `2c85d185dca00ffd60a67b529c8e937ec4df1d5d` merged on
  [main](https://github.com/ChrisTheITstudent/AutoTrader/commit/9c9635cb1ba1a4a7e6f8689007c5fa43cab9690d).
  The complete tree and all 42 changed files matched the reviewed
  copy. Reviews are AI-assisted self-reviews. See
  [PR CI](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52099267181)
  and [main CI](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52099962136).
- PR CI passed 1,961 backend tests including 19 PostgreSQL server
  crash cases, 39 frontend tests, build, both dependency audits
  and Compose checks. The existing Starlette TestClient warning
  remains. Ruff and strict native and Windows-target typing passed.
- The isolated local backend suite passed 1,960 tests. One PostgreSQL
  binary check was skipped locally and ran in CI. An inherited
  proxy setting and a standard-input test harness interfered with
  initial attempts. Reran offline with a clean invocation that
  supported spawned test workers. All 105 focused checks passed.
- Chromium on Linux verified the local workflow, widths from 320 to
  1,280 pixels, automatic retry, failed audit, code invalidation and
  service restart. Corrected immediate port reuse and checked that
  the owner instructions and screenshots matched the result.

## Controls carried forward

Retain AUD 50 simulated starting capital for each independent account.
Keep the 0.5% estimated loss limit per trade, 2% daily suspension,
10% peak drawdown stop and all [exposure limits](M4_ACCEPTANCE.md#m4-decision-for-the-offline-simulator),
including 50% of verified equity and the AUD 25 ceiling. Retain
every provider, execution, recovery, approval and emergency control.
No pooling, deposits, borrowing, shorting, leverage, spending,
real funds or broker permissions.

Learning days, forward days and qualifying trades remain **0 of 30,
0 of 60 and 0 of 500**. All [performance and approval gates](../requirements/M0.md#provisional-live-gate)
remain in force. M12 and M13 have not begun.
