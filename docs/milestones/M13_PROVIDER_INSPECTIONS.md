# M13 paper provider inspections

**M13-70 applies to [fresh Trial D](M13_FORWARD.md#fresh-trial-d).**
Preserve every previous program. Do not repeat an interrupted start.

## Trial D publication

Trial C could avoid an isolated busy period before capture but a
connection could overlap the later publication check. Trial D keeps
the original admission rule. After capturing inputs it reserves idle
providers before changing accounts. If a connection is already in use,
the first eligible overlap can discard that sample before mutation.
The two points share a single omission allowance. No second deferral,
backfill or retry after a failed check is possible.

During a reservation, new checkouts wait while the simulation computes
the result and verifies the files. The reservation ends before ledger
append and display construction. A failed inspection or queued checkout
timeout prevents publication. Both waits retain the 250 ms limit.
Brief overlaps may increase gaps. Slow computation can delay checkouts.
Only the paper program holds this reservation.

When known, `incident_aest` and `incident_elapsed_ms` refer to the fault.
`elapsed_ms` and `publication_age_ms` refer to report rendering.
`skipped_after_capture` is a subset of `busy_slots`. These counters omit
other causes of missed observations. System load alone cannot identify
the cause of an individual delay.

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

## Trial C scheduling

[Trial C](../../backend/scripts/forward_paper.py) checks for busy
provider connections before starting a scheduled inspection. When an
observation falls due every two seconds, a healthy tracker can show
that a worker still holds a market or depth connection. The scheduler
polls at intervals of up to 15 ms until the connection returns or
250 ms have elapsed since the due time.

If still busy, it skips that observation. The first such gap prints
**Provider storage busy. Missed one observation. No backfill.** There
is no price capture, simulated order, model update or ledger tick for
that slot. The next recorded observation preserves the gap.

While waiting for the next slot, the writer checks the clock and
stop state with sleeps capped at 250 ms. While connections remain
in use, [waiting checks](../../backend/scripts/windows_forward.py)
validate the writer lease, supervision, console, directory, revision
pin, earlier histories, free space and all five required files.
Only the names `market.db-journal` and `depth.db-journal` may also
appear. The writer avoids querying their metadata during a write.
These checks cannot authorise any observation. An idle check during
the gap runs a full inspection.

The next due observation must enter the normal inspection even if
connections are still busy. No second consecutive deferral is allowed.
The existing 250 ms drain limit applies to each full inspection,
including a checkout that races with the initial scheduling check.
Capture, publication and clean pause still require full checks.
A broken tracker, failed check or emergency ends the attempt.
No failed inspection is retried. Risk and midnight rules still apply.

## Read a stop report

The [paper reporter](../../backend/scripts/paper_diagnostics.py) prints
a short explanation and one JSON line after a handled failure. Read
the line in order. Fields ending in `_ms` use milliseconds.

| Field | Meaning |
|---|---|
| `phase`, `stage`, `reason` | Last activity, location of the failure and error category |
| `point` | Check location, including `before_capture`, `before_publish` or `missed_slot` while monitoring a gap |
| `busy_slots` | Observations deliberately skipped for busy providers in Trial C. Other missed intervals are excluded. |
| `sites` | Up to four fixed stage labels with source line numbers and categories. Use the matching release. |
| `gate` | First recorded problem in the connection tracker, even if cleanup raises a different error |
| `waited_ms`, `limit_ms` | Measured wait and configured inspection limit. Scheduling can increase the measured time. |
| `active`, `market_active`, `depth_active` | Outstanding connections at that instant, in total and by database |
| `oldest_ms`, `blocked_store` | Age of the oldest outstanding connection and which store requested a blocked checkout, when known |
| `market_phase`, `depth_phase` | Last tracked operation on each store's oldest active connection, when known. Possible values are `execute`, `commit`, `rollback` and `other`. |
| `market_oldest_ms`, `depth_oldest_ms` | Time since checkout of each oldest connection, including earlier operations and any wait. It cannot time a single operation. |
| `last_published` | Most recent observation count published by this process. A rejected update cannot advance it. |
| `elapsed_ms`, `publication_age_ms` | Time to reporting from child startup and from the last publication, including cleanup |
| `report_delay_ms` | Time between the first observed failure and rendering the Trial C report |
| `pc` | Local [Windows measurements](#windows-measurements) in the same JSON line, or `null` if unavailable |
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
the UTC report time. The file is limited to 3,072 bytes.
The child never overwrites a report. The program
never reads a report to decide whether to launch. A supervisor failure
can produce a shorter line. A closed terminal, power loss or termination
of both processes can leave no report. Keep all files in that case.

## Windows measurements

After acquiring the Trial C writer lease on Windows, the [local monitor](../../backend/scripts/windows_health.py)
samples about once per second into a bounded memory buffer. The `pc`
summary covers available readings in the 30 seconds ending at the first
observed failure. It excludes later readings during cleanup. Five-second
peaks help distinguish a recent change from earlier activity.

| Field inside `pc` | Meaning |
|---|---|
| `window_s`, `samples`, `last_age_ms` | Window length, number of readings and age of the last reading at failure |
| `cpu_peak_pct`, `app_cpu_peak_pct` | Highest interval CPU percentages for the PC and the paper process respectively |
| `ram_free_min_mib`, `disk_free_min_mib` | Lowest available physical memory and free space on the trial volume, in MiB |
| `disk_read_peak_ms`, `disk_write_peak_ms` | Highest interval averages for [disk reads and writes](../../backend/scripts/windows_disk.py). Individual operations may take longer. |
| `disk_queue_peak` | Largest sampled disk queue |
| `cpu_peak_5s_pct`, `app_cpu_peak_5s_pct` | CPU peaks within the last five seconds |
| `disk_read_peak_5s_ms`, `disk_write_peak_5s_ms`, `disk_queue_peak_5s` | Peaks of interval averages and sampled queue within the last five seconds |
| `sample_gap_max_ms`, `clock_shift_max_ms` | Longest gap between samples and largest difference between elapsed wall time and elapsed monotonic time |

A time-limited [Windows System log query](../../backend/scripts/windows_events.py)
checks the 60 seconds ending at the same failure. The `pc.events_60s`
flags are `storage`, `sleep_wake`, `clock_change` and `resource_exhaustion`.
A value of `true` means a selected event matched. A value of `false`
means the query succeeded without a match. An unavailable measurement,
denied query or timeout can produce `null`. Machine activity can be
unrelated to the simulator. A matching event alone cannot identify
the cause of a delay.

These optional measurements have no role in control decisions. The
report contains no raw event logs, names of users or machines, paths,
SQL text, parameters, dashboard codes or account details. There is no
separate PC report or automatic upload. Share only the JSON line.

## Verification

Exercise overlapping transactions on both stores, cancellation,
rollback, invalidated or detached connections, inspection failure,
residual files, emergency stops and clock changes. Check that a failed
guard cannot publish a tick. Test synthetic Windows databases with
connections open between transactions before a separate launch review.
An offline test cannot certify sustained operation with public feeds.

Check one missed observation, a busy next slot, an emergency during
the gap and an unsafe file. Verify that the report uses the first fault,
excludes cleanup samples and handles inaccessible counters or events.
Four synthetic launcher integration cases passed, including emergency
handling. Native Windows testing of Trial C remains pending. See the
[Trial B verification record](SPRINT.md#verified-in-pr-128).
