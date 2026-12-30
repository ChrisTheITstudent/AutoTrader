# M13 interrupted history review

**Keep both simulations and Horizon lab stopped.** Keep the original
programs and histories. Do not change a revision, add a pause or remove
a file. Follow the [unexpected stop procedure](../USER_GUIDE.md#if-the-paper-process-stops-unexpectedly).

## What a match means

The [offline review](../../backend/app/horizons/interruption.py) checks
one interrupted first session. It returns counts for recorded, eligible
and missed observations and the minimum model updates in each profile.
It always reports `restart_authorised=False` on success. A failed check
returns no report. No launcher calls this module.

Two copies can share the same error. Matching them cannot prove their
origin or identify the cause of a stop. The review cannot recover an
observation that the writer did not commit.

## Engineering scope

Use isolated, stationary copies only. The caller must verify the local
paths, clock, original release and ownership of the copies. The caller
must exclude writes and replacements throughout the check. No Windows
wrapper or permission to inspect the owner's files is included.

- Check both folders for exactly five regular files. Reject a stop,
  a staged write, database sidecars, unexpected links or a changed pin.
  Check SQLite headers before opening any database. Require separate
  directories with matching file digests.
- Open only the checkpoint databases in read-only mode. Check SQLite
  integrity. The two provider stores share a schema. Check that trade
  rows and depth rows exist in their respective stores only. This is a
  structural check. It cannot authenticate individual provider quotes.
- Check every ledger sequence number, including the lower bound. Replay
  the published chain with the [reader](../../backend/app/horizons/reader.py).
  Require a start, one open and one or more ticks. Reject a pause,
  another open, a terminal event or an incomplete publication.
- Recheck file identities, sizes, modification times and digests in
  both folders. Discard the review if a check fails. Never print
  exception text, paths, database content or identifiers to a shared log.

## Verification

The [synthetic review tests](../../backend/tests/test_interrupted_review.py)
compare the full in-memory account and model values against the writer.
This includes model coefficients, forecast queues, reservations, previous
prices, order identifiers and risk state. One test changes a coefficient
while the displayed results stay the same. The comparison detects it.

The [order tests](../../backend/tests/test_interrupted_orders.py) cover
a reserved purchase and a pending sale. The first observation after an
interruption cannot fill either order. A later sale needs a new decision.
After two missed Brisbane midnights, new purchases remain blocked even
after a permitted sale. The same-day control permits a new purchase.

A separate offline experiment used a synthetic journal from PR #123.
The reviewed reader reconstructed the state of all 24 accounts in both
profiles combined. The normal revision check refused an in-place upgrade.
The files stayed unchanged. Neither this experiment nor the tests used
the owner's Windows history. The report alone does not compare two
engines or reconstruct the inputs to the market comparison screen.

## Next decision

Owner approval is required before building a separate writer that can
use a verified history from an earlier revision. Keep the original
launcher unchanged. The design must prevent duplicate continuations,
preserve all stops and record the gap. Test failures during creation,
publication, pause and replay before considering a Windows handover.
The [provider inspection change](M13_PROVIDER_INSPECTIONS.md) still needs
full Windows verification. M13 and M13.1 remain open.
