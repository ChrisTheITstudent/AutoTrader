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
