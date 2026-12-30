# M13 paper provider inspections

**Keep all launch holds in effect.** This maintenance change does not
authorise a start, resume, migration or update to a pinned program.

## If the paper process stops

Preserve the programs, history and all temporary files. Never remove a
journal, clear a stop or reset an account. Follow the [unexpected stop
procedure](../USER_GUIDE.md#if-the-paper-process-stops-unexpectedly).

- `provider_busy` means the writer could not confirm exclusive access
  for inspection. A wait can expire or connection tracking can fail.
- `journal_present` means a provider rollback journal remained during
  the inspection. Preserve it for review.

A successful replay cannot supply a missing clean pause.

## M13-61 implementation

A temporary SQLite rollback journal can disappear during inspection.
Two successive file queries can both report zero hard links. The
immediate metadata check in [PR #124](https://github.com/ChrisTheITstudent/AutoTrader/pull/124)
does not coordinate inspection with the writers. A wait of fixed
duration cannot establish that a transaction has ended.

One [gate](../../backend/app/forward/provider_gate.py) tracks both
paper feed pools. The [paper process](../../backend/scripts/forward_paper.py)
registers pool event listeners after schema setup and before starting
the feed workers. Each inspection pauses new connection checkouts.
Existing users have up to 250 ms to return their connections, including
commit or rollback. Cancelling an asynchronous request does not release
its worker's connection. Tracking failures block further use.

The writer checks for an emergency marker before waiting, after the
wait and after the file checks. It retains lease, directory, free space
and file checks. Both provider rollback journals must be absent.
A failed inspection blocks queued writes. If cleanup reports a
secondary feed error, the paper process preserves the original failure.

The writer releases the gate after a successful inspection and checks
the clock again. Price capture can then use the database. A second
inspection runs before publication. There is no transaction retry,
price backfill, model transfer or change to risk or qualification rules.

## Read a stop report

The [paper reporter](../../backend/scripts/paper_diagnostics.py) prints
a short explanation and one JSON line after a handled failure. Read
the line in order. All intervals are in milliseconds.

| Field | Meaning |
|---|---|
| `phase`, `stage`, `reason` | Last activity, location of the failure and error category |
| `point` | A check before price capture, before publication, or elsewhere |
| `sites` | Up to four fixed stage labels with source line numbers and categories. Use the matching release. |
| `gate` | First recorded problem in the connection tracker, even if cleanup raises a different error |
| `waited_ms`, `limit_ms` | Measured wait and configured inspection limit. Scheduling can increase the measured time. |
| `active`, `market_active`, `depth_active` | Outstanding connections at that instant, in total and by database |
| `oldest_ms`, `blocked_store` | Age of the oldest outstanding connection and which store requested a blocked checkout, when known |
| `last_published` | Most recent observation count published by this process. A rejected update cannot advance it. |
| `elapsed_ms`, `publication_age_ms` | Time to reporting from child startup and from the last publication, including cleanup |
| `child_exit` | Abnormal child exit status if the supervisor observed one |

A missing field or `null` means the information was unavailable.
For example, a `drain_timeout` with two active market connections means
the check could not start because those connections had not returned.
A `checkout_timeout` means a worker waited too long for inspection
to finish. Neither result proves database damage or identifies the
reason for the delay. Other categories identify duplicate checkout,
unmatched return, detachment, a second inspection or an incomplete
check. No report verifies saved history or grants a restart.

The child uses a new text file in the verified local profile after
lease acquisition if space and permission allow. The file name contains
the UTC report time. The child never overwrites a report. The program
never reads a report to decide whether to launch. A supervisor failure
can produce a shorter line. A closed terminal, power loss or termination
of both processes can leave no report. Keep all files in that case.

## Verification

Exercise overlapping transactions on both stores, cancellation,
rollback, invalidated or detached connections, inspection failure,
residual files, emergency stops and clock changes. Check that a failed
guard cannot publish a tick. Test synthetic Windows databases with
connections open between transactions before a separate launch review.
An offline test cannot certify sustained operation with public feeds.

M13 stays open. The previous [PR review](https://github.com/ChrisTheITstudent/AutoTrader/pull/124#pullrequestreview-6556184382),
[PR checks](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52688354073)
and [main checks](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52692488257)
are the baseline for this change.
