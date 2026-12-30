# M13 supervised paper continuation

**Historical procedure. Keep the continuation closed.** Preserve the
originals and the claim. Do not run the steps below. Use only the
[separate Trial C handover](../USER_GUIDE.md#start-trial-c). Keep Trial B
closed too. The Trial C emergency command applies only to Trial C.

## Before starting

An interrupted writer cannot resume normally. This procedure starts a
separate segment for the same paper accounts. It does not repair the
original files or insert a pause.

1. Use the original private Windows profile and ordinary PowerShell.
2. Leave both earlier simulators and the lab closed.
3. Check the system clock and allow at least 2 GiB of free space.
4. Use the one-time handover exactly once. Do not use a previous command.
5. Leave the window open during setup and both replays.

The command verifies a new checkout, installs locked dependencies there
and tests file sharing with disposable databases. The two readers can
take several minutes. If a check fails or a stop appears, keep every file.
Do not start again. Report only the fixed stage or category.

## Confirm the continuation

1. Wait for **Forward paper only**. Use the [paper dashboard](../USER_GUIDE.md#open-paper-accounts).
2. Check the original run identifier and start time privately.
3. Check that the saved observation count advances. The second number
   includes missed intervals. The gap can be large.
4. Check both cost profiles. Completed model updates remain. Forecasts
   without a known outcome expire. A pending order cannot fill across
   the gap. A new order needs a fresh decision.
5. If anything differs, pause the writer. Keep the window open until
   you see the final confirmation.

A gap across Brisbane midnight without a closing valuation blocks new
purchases. Existing exit checks remain in effect. Do not reset accounts
or stops. A later price cannot repair a missing close.

## Pause or stop

For a normal pause after updates start, press **Ctrl+C** once. Wait
for **Paused. Continuation saved. No qualification credit.** and the
PowerShell prompt. The browser alone cannot confirm a clean pause.
Keep the entire continuation folder, the adjacent claim and all parent
files. A later resume requires the same release and a clean pause.

**Warning.** An emergency stop is permanent. Keep the original stop marker.
Never clear a stop. If the process exits without the final confirmation,
keep all files. Do not retry, including after a partially completed setup.

## Engineering checks

The [supervisor](../../backend/scripts/windows_forward.py) distinguishes
the continuation and its clean resume from both original launch modes.
The [child](../../backend/scripts/continued_paper.py) reserves both
loopback ports and serves only the paper dashboard. The handover supplies
the expected sample, eligibility, gap and model update counts locally.

The [native check](../../backend/scripts/continuation_probe.py) requires
a real commit and rollback, exclusive provider inspection, database
integrity and read sharing that denies write and rename access.
The [file guards](../../backend/scripts/windows_ancestry.py) hold both
original paper copies read-only and exclude the archived writer.
The [offline review](M13_INTERRUPTION.md) examines the checkpoint.
The [second interpreter](../../backend/scripts/compare_ancestry.py)
replays the source with its original verified reader. The caller compares
the full account and model values, event position, identifier and time.
No original code runs in the new writer's interpreter.

The one-time claim binds the two revisions, history, sequence, start,
anchor and five file digests to a distinct segment identifier. Exclusive
creation and a disk flush precede the separate folder. A partial or
unpaired record blocks automatic recovery. Keep both. A local record
cannot prove that a whole machine was never rolled back.

The [linked journal](../../backend/app/forward/linked.py) reconstructs
the parent once, then replays only the child events. It checks the
original clock and marks each interruption. The first observation after
an opening cannot count as uninterrupted evidence. The dashboard keeps
the original identity. The child stores its own provider data, events,
anchor and clean pause seals. Any later review needs both parent copies
and the claim. A second interruption requires a new investigation.

Synthetic tests cover file sharing with mocked Windows calls, competing
claims, reconstruction, publication failures, stops, gaps and exact
replay after a clean pause. Native operation on the owner machine and
sustained public feed stability remain field checks. M13 stays open.
