# M3 operational acceptance

## M3 decision for the offline simulator

**Closed on 26 December 2026 for offline simulation.** Chris approved
[PR #70](https://github.com/ChrisTheITstudent/AutoTrader/pull/70) at
`316a3b346eab9ed89a96778d8c8239691ef59cf0` on the unchanged base
`afd314e16d28e2b462f03e37bd253cc1b6c1325b`. The reviewed tree matched
[main after merge](https://github.com/ChrisTheITstudent/AutoTrader/commit/e1705bfc326d0b8e8e42c1c56196d294268be972).
Backend, frontend and Compose passed on the [pull request](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51776834522)
and [main](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/51808559958).
Acceptance covers BTCUSDT and ETHUSDT with one simulated AUD 50 balance.
Automated trading and learning stay off. [M4](M4.md) starts with design review.

The [paired Linux check](#paired-linux-evidence-on-pr-61) and
[Windows owner check](#windows-owner-check-on-pr-63) each reconciled 180
scheduled decisions to AUD 46.14029420 and zero holdings. The deliberate
AUD 3.85970580 loss tests costs. The separate
[Windows market hour](#windows-developer-hour-on-pr-68) passed on the
same application and collector code. No interval received credit for
samples from another run.

The [failed ETH exercise](#ethusdt-outage-in-the-first-five-minutes),
[open trade gap](#aud-trade-and-liquidity-review) and previous AUD
disagreements remain adverse evidence. A later pass cannot establish
their causes or eliminate them. Keep the existing missing-price and
disagreement vetoes. See the [sprint board](SPRINT.md) for follow-up.

## Evidence and scope

| Check | Evidence or condition |
|---|---|
| Sustained pacing | 180 synthetic decisions at 10-second start intervals over 1,800 real seconds. Reject a missed slot. Require completion before 1,860 seconds. |
| Recovery | Pause after decision 61 with inventory, reconnect and interrupt transaction 121 between balance update and journal insertion. Check checkpoint 120, resume and reverify all records. |
| Accounting | Independently check the 180 prices, 293 ms modeled observation delay, fees, cost basis, units, cash and realized AUD. The flat ending balance must equal AUD 46.14029420. |
| Resource profile | Record process CPU seconds, peak working sets, ledger file size, scheduling lag and peak temporary market database size. Inspect host headroom manually. No peak memory budget has been accepted. |
| Market availability | Concurrent public-only M2 soak with 250 ms depth sampling target. Apply existing M2 owner checks and compare the completed journal with the final JSON. Keep both child exit codes. |
| Separate checks | Emergency stop, PostgreSQL rollback, passive crossing, fee stress, cancellations and compatibility remain covered separately. The paced synthetic workload does not consume the concurrent market stream. |
| Limits | The evidence below covers specific workloads and hosts. Venue costs still need calibration before operational use. Retain all M0 gates and the requirement for independent risk controls. |

Earlier decisions below apply to their named runs. The most recent
review is [the #68 market hour](#windows-developer-hour-on-pr-68).
The commands are for future verification. No repeat is requested.

## Windows verification after merge

Use Windows PowerShell, 64-bit Python 3.12 available as `py -3.12`, and Git with access to the private repository. Allow network access for the clone, locked packages and public market data. The command checks the exact reviewed main revision before running the downloaded code. Keep the PC online and awake for about 30 minutes plus setup and review. The worker timeout is 40 minutes per process. Do not run another soak from that checkout. The temporary virtual environment uses the project's hash-locked dependencies. The commands retain the environment and evidence under a unique local folder. No administrator privileges, Docker, exchange account or trading credentials are needed.

```powershell
& {
    $ErrorActionPreference = 'Stop'
    $expected = Read-Host 'Enter the reviewed 40-character main merge SHA'
    if ($expected -cnotmatch '^[0-9a-f]{40}$') { throw 'Invalid SHA' }
    $dir = Join-Path $env:LOCALAPPDATA ("M3-" + [guid]::NewGuid().ToString('N'))
    git clone --depth 1 --branch main https://github.com/ChrisTheITstudent/AutoTrader.git $dir
    if ($LASTEXITCODE -ne 0) { throw 'Clone failed' }
    $head = git -C $dir rev-parse HEAD
    if ($LASTEXITCODE -ne 0 -or $head -ne $expected) { throw 'Unexpected main revision' }
    Push-Location "$dir\backend"
    try {
        py -3.12 -I scripts/windows_m3.py $expected
        $exitCode = $LASTEXITCODE
        if (!(Test-Path .\logs\owner-summary.json)) { throw "Check $dir\backend\logs" }
        $json = Get-Content -Raw .\logs\owner-summary.json
        $report = $json | ConvertFrom-Json
        if ($report.commit -cne $expected) { throw 'Report revision mismatch' }
        $json | Set-Clipboard
        Write-Host "Summary copied. Runner exit $exitCode."
        if ($exitCode -ne 0 -or $report.passed -ne $true) {
            throw 'Verification incomplete or failed. Keep the summary and local evidence.'
        }
        & .\.venv\Scripts\python.exe -E -s -m scripts.review_owner_m3 .\logs\owner-summary.json --commit $expected
        if ($LASTEXITCODE -ne 0) { throw 'Summary review failed. Keep the original files.' }
        Write-Host 'Summary consistent. Review the results before any milestone decision.'
    } finally {
        Pop-Location
    }
}
```

Share only the clipboard report for review. The summary adds the control test and owner runner exit codes. The original report on disk is unchanged. Require both exit codes to be zero and inspect review flags before accepting. Keep the database, console and journal private. A failed or interrupted test must remain identifiable. Do not reuse the evidence directory or combine different runs. A failed worker, unmatched journal, changed checkout or missing evidence prevents a pass. The owner command is Windows-specific. A developer can run the paced component alone from backend with `python -m scripts.paper_wall`.

The last command rechecks the summary on the same computer. For each
exercise, the two symbols share a clock. When the primary price was
hidden at the same instant, both must see the same number of hidden
samples and the same restoration time. Their recovery times may differ.
A stale or disconnected venue cannot supply a fallback. If records are
missing or contradict each other, keep the originals for investigation.
The archived #46 Windows summary predates detailed timestamps and first
loss records. Its exact revision alone may omit those fields in the
offline Windows review. The new runner always requires them.

## Linux evidence on 22 December 2026

The 1,800-second public-only Linux run at a 250 ms depth target passed the M2 aggregate checks with 900/900 polls. Archive checks passed for 24,974 BTC and 21,158 ETH events. Depth was healthy on 892 polls with one resync, no sequence gaps and no unrepaired trade gaps. CPU time was 91.32 seconds and peak temporary database size was 31,248,384 bytes. Sampled process peak resident memory was 134,680 KiB. These observations describe one environment only.

Usable AUD quotes covered 872/900 polls including 114 from backup. Trade coverage was exactly 855/900, comprising 767 Kraken and 88 CoinJar selections. Of the 45 missing trade conversions, 16 had unavailable or unaligned symbol inputs, one lacked fresh trades and 28 were disagreements. The run ended with an open gap spanning 54.001 seconds between observed misses. The last five-minute interval provided only 122/150 trade conversions. No evidence of subsequent recovery is available in that window. Review the end gap and require follow-up evidence before operational sign-off. The Windows report surfaces an open gap and exact-minimum coverage as separate review flags. Existing pass thresholds are unchanged.

## Provider recovery follow-up - 22 December 2026

The Windows command above now keeps worker stderr locally in separate .err files.
Share only `logs/owner-summary.json`. Inspect async_error_lines and review_flags. Fatal callback
markers fail verification even when the worker exits normally. The counts refer
to matching lines, so multiple lines may describe one incident.

For aud_provider_disagreement, inspect market.aud_conflict_counts and
market.aud_conflict_samples. Each label has a first sample with compared prices,
range in basis points and first and last poll numbers. Occurrences may be
discontinuous. Identity conflicts have no price range. Extrema alone do not
establish which provider is wrong. Reject conflicting rates and require fresh
agreement before conversion. An all_observing_none_fresh outcome instead means
no eligible trade was available. A midpoint cannot satisfy trade coverage.

A 180-second Linux baseline had 39/90 trade conversions, 51 polls without fresh
trades, 90 usable quotes and no disagreements. The subsequent concurrent run was
interrupted. Its 19-minute checkpoint had 571 scheduled observations, zero missed
slots, 527 primary and 44 backup quotes, 568 trade conversions, three initial
polls without fresh trades and no disagreements. One quote retry and one
CoinJar failure followed by recovery were recorded. No invalid-state callback
appeared in the retained stderr. The pause at 61 and rollback at 121 succeeded.
SQLite integrity passed with 124 entries. No final reconciliation, archive result
or 30-minute pass can be inferred. Partial journal conflict fields and the Windows
stderr collector were added during this run and tested separately.

Keep M3 open pending an uninterrupted run, Windows owner verification on the
approved merge revision, review of provider conflicts under varying conditions,
resource review and the existing operational gates.

## Uninterrupted Linux evidence - 22 December 2026

The worker processes started on the unchanged tree of merge
`28501277f515f9b1eb72c28b8503d837a24daa80`. Both exited zero. The Windows
assessment reported only the host mismatch. This run predates the proposed
Independent Reserve retry change. The final journal matched the market report.

| Observation | Result |
|---|---|
| Wall time and schedule | 1,800 seconds of public sampling, 900 polls, zero missed slots |
| AUD trades | 900 Kraken selections, zero disagreements, no backup trade selection |
| Usable quotes | 895/900, including 48 backup selections. Worst five-minute interval 146/150 |
| Independent Reserve | Fresh 690/900. 14 failed attempts, three recovery transitions. An invalid spread was observed during retry |
| Depth | 894/900 healthy, one resync, zero sequence gaps |
| Replay | Verified 55,880 BTCUSDT and 43,753 ETHUSDT events. No unrepaired trade gaps |
| Recovery | All 12 reference drills passed. Both workers had zero detected asynchronous error lines |
| Paper | 180 fills, pause after 61, rollback at 121. Reconciliation passed with AUD 46.14029420 cash, AUD 3.23875895400 fees and zero inventory |
| Pacing | 1,800.191 seconds, maximum lag 108 ms |
| Resource profile | Market and paper peak resident bytes 165,253,120 and 60,833,792 respectively. CPU seconds 157.23 and 0.84. Temporary database peak 40,914,944 bytes. Ledger 413,696 bytes |

The workload measures execution costs on synthetic orders. It does not establish
profitability. Windows qualification, repeat measurements under varying liquidity,
and an observed need for alternate trade selection remain separate evidence gaps.
No failed interval was combined with this run.

### Backup book recovery follow-up

Inspect `final_quality_counters.book_recovery.wide_books` in new reports.
It counts a subset of failures, so do not add it to the failure total.
A fresh, advancing, uncrossed book above 25 basis points remains rejected.
Poll it again after the normal five seconds. A repeated or older timestamp
cannot restore eligibility. Other errors retain backoff and provider delays.
A simulated 122-second wide spread followed by a valid book produced 25
rejections instead of five, detecting recovery at second 125 instead of 155.
This increases requests during wide markets within normal polling frequency.
Repeat sustained verification on the new revision before attributing a
real-world availability improvement to this change.

## Acceptance review - 22 December 2026

**Decision - M3 remains open.** The owner report for merge
`28501277f515f9b1eb72c28b8503d837a24daa80` passed independent market and
ledger reassessment. Both processes exited zero without detected callback
errors or review flags. Windows collected 892 of 900 slots with 892 trade
conversions, 888 usable quotes (31 backup), 885 healthy depth samples and
623 fresh backup books. The 180 fills reconciled to AUD 46.14029420 and zero
inventory. Maximum start lag was 344 ms. Market and paper working sets peaked
at 128,483,328 and 70,455,296 bytes respectively. These measurements describe
one host. The supplied report includes a journal summary, not the raw journal.
This run precedes the backup polling change and does not attest to the
permanent stop tests.

### Backup recovery on 5b15aa626e5ed7d855ae3154f07287b354691b54

Two Linux sessions ended during automated permission review timeouts. Keep
the first three-minute checkpoint separate. The retry reached minute 23 with
691 scheduled observations and no skipped slots. Every quote was usable,
including 25 backup selections. Independent Reserve had 654 fresh book polls,
eight failed attempts, two wide rejections and seven recovery transitions.
No disagreement was recorded. The book recovered, but trade coverage failed.

- Kraken supplied 561 trade conversions and CoinJar supplied 24. Only 585
  of 691 observations qualified. Even the best possible final total was
  794 of 900, below the required 855.
- The 106 midpoint substitutions formed one gap spanning 210.002 seconds
  between observed misses. All venues were observing for 89 misses. At
  least one feed was impaired for 17. There was no eligible fresh trade
  for either group. Observing alone cannot establish exchange liquidity.
- The fourth five-minute window had 48 trade conversions out of 150.
  The next partial window recovered to 91 of 91. Keep the original gap.
- Pause and rollback drills succeeded. The interrupted database passed
  SQLite integrity with 142 entries. No complete settlement or archive
  result is claimed for this run.

### Other evidence and exit conditions

The automated selector test covers 1,440 synthetic minute observations in
180 cycles across four backup trade venues, including loss of confirmation,
conflicting prices, expiry and restoration. It does not measure network uptime.
The 48-hour accelerated cost scenarios processed 768 decisions each. At 10
and 20 basis points per leg all filled. At 50 basis points 342 filled and
426 were rejected, equally split between exposure and short-sale guards.
These tests do not count toward the M0 live gate.

Recheck the revised provider code on Windows with the control tests above.
Investigate trade age versus receipt delay and provider health during low
liquidity. Require uninterrupted evidence across varied conditions, retain
the failed window, and review costs against the eventual venue before
operational use. Never count a midpoint as a trade. M4 risk controls and
all later live approvals remain separate.

## 22 December 2026 - post-#25 review

M3 remains open. On merge `0342fdc37315670de8b976663dff58e8a2b44659`
the concurrent Linux workers completed the full interval. The market worker
correctly exited 1, the ledger exited 0 and neither reported callback errors.
The journal matched the final report. All 900 slots were collected. Both
archive checks and reference drills passed. The ledger reconciled 180 fills,
AUD 46.14029420 ending cash and no inventory after pause and rollback.
Peak resident sizes were 142,630,912 bytes for market and 60,846,080 for paper.

- Trade conversions were 850/900 (minimum 855). Usable quotes were 851/900
  (minimum 856), including 18 backups. One missing trade coincided with a
  feed impairment and no fresh trades. All other misses were disagreements.
- Polls 365 through 413 rejected OKX USDT-AUD trade 93640 at 1.554 against
  Kraken midpoint 1.53855, a range of 100.419226 basis points. Kraken trade
  was 1.5388 and Independent Reserve midpoint 1.538995 at the first rejection.
  OKX public trade history confirmed the native ID, size 19.305 and timestamp
  1797929059579 ms. The database first recorded it 52.239 seconds later.
  The source transition back to trade occurred just after the five-minute
  event lifetime. This supports real divergence among eligible observations,
  without establishing which venue was correct. Keep the 100 bps veto.
- The new regression repeats the observed prices using fresh receipt times.
  It requires rejection at the age limit and recovery one millisecond after
  expiry when remaining eligible sources agree. It does not recreate network
  timing. Adding another source cannot negate a valid conflicting pair.
- Updated Windows evidence including permanent stop tests remains due. Keep the
  earlier Windows pass separate. Repeat varied-condition acceptance and review
  new failures before closing M3. No threshold or source exclusions approved.

### Investigating additional venues

From backend, optionally run `python -m scripts.aud_candidate --seconds 1440`
to observe [CoinSpot completed orders](https://www.coinspot.com.au/v2/api#histordersmarket).
It uses a separate public GET, never the price selector. The newest timestamp
across both sides is a single observation. Matching buy and sell records and
missing native trade IDs prevent treating these as independently verified fills.
The 24-minute probe recorded 42 attempts, 15 within five minutes of the reported
completion, 26 older and one timeout. These observations are not synchronized
polls or proof of independent liquidity. A historical completion at
1797926302677 ms overlaps the earlier #24 gap, but timely delivery then is unknown.
Binance AUDUSDT was on BREAK and USDTAUD invalid. Coinbase returned no product,
Gemini returned an empty list and Crypto.com listed no direct instrument in the
checked responses. No new venue was admitted.

For future runs, inspect aud_evidence.gap_age_counts. Each missed trade poll
contributes one cached observation per provider. Compare event_old, receipt_old,
both_old, no_record, clock_skew and within_age against the outcome counters.
These measurements use the diagnostic client's clock immediately after reading
the snapshot. Within-age records may still fail provenance, state, agreement
or alignment checks. No age category grants eligibility.

## Independent liquidity observations, 22 December 2026

From backend, run `python -m scripts.aud_liquidity --seconds 1440` for an
optional public [OKX](https://www.okx.com/docs-v5/en/) trade and book check.
The USDT-AUD trade request precedes the top-of-book request. Different times
and repeated IDs are expected. The book describes current displayed prices,
not the historical book at execution. The script uses the same spread and
age validators as the application but cannot supply prices to it.

The 24-minute check had 42 valid book responses and one read timeout.
All 42 book timestamps were distinct. Each spread was 77.7706 bps, above
the 25 bps quote limit, with the same expired last trade 93645. A separate
28-minute CoinSpot check found five distinct latest completion timestamps
over 50 attempts. Of these attempts, 22 were within the age limit, 27 were
older and one failed. Neither probe establishes independence of underlying
liquidity, usable depth or an alternative price for the earlier conflict.
Neither probe enters acceptance counts.

Keep the current veto on every eligible conflict. A possible future study
would compare a trade to a contemporaneous same-venue book and independent
venue quotes. The owner must approve any qualification changes before
implementation. Do not exclude a venue based on a later wide book, count a
midpoint as a trade or infer a fill from a quote.

### Post-#26 acceptance review

Merge a4f11e22c7eddde0104d52178dc2eb80de40cca7 remains **incomplete**
for market acceptance. Two permission-review timeouts interrupted the
Linux jobs. Do not combine the three-minute and 29-minute checkpoints.

- The retry collected 871 of 871 scheduled polls through minute 29.
  All had fresh Kraken trade conversions and usable quotes. Four used
  backup quotes. Depth was healthy on 863 polls. No disagreement occurred.
- The paper worker completed 1,800.166 seconds and reconciled 180 fills.
  Cash ended at AUD 46.14029420 with no position. Pause at 61, rollback
  at 121 and maximum start lag 109 ms passed independent validation.
- SQLite integrity passed. Separate offline replay from a copy of the
  retained database covered the journal start through the last audit event.
  It verified 40,412 BTCUSDT and 29,513 ETHUSDT events, 29 complete minutes
  each and zero missing internal trade IDs or minutes. This reconstruction
  cannot supply the missing final health counters or process exit.
- Require completed Windows evidence at the current reviewed revision
  including the stop suite. The shorter launcher above preserves the
  individual report and adds process exits in the shareable summary.
  Linux tests use simulated Windows orchestration. They cannot attest to
  the owner's Windows runtime. Retain the earlier failed market evidence
  when reviewing sustained reliability. No M3 closure or M4 activation.

## Windows owner review after #27 - 22 December 2026

The owner completed verification at 3c96a113e87038608b83f439156603aed6e90544.
**M3 remains open for sustained AUD trade availability.** No immediate repeat
of the same Windows procedure is needed. The original summary stays private.

- Control suite and paper worker exited zero. Independent paper checks passed
  for 180 fills, pause after 61, rollback at 121, zero inventory, AUD 46.14029420
  cash and AUD 3.23875895400 fees from AUD 50. No asynchronous errors reported.
- Market and wrapper exited 1. One missed slot left 899 observations.
  All had usable quotes including 23 backup selections. Depth, recovery drills
  and archive checks passed. No price disagreement occurred.
- 848 trade conversions (94.33%) fell seven short of the minimum 855.
  Kraken supplied 784, Independent Reserve 54 and BTC Markets 10. The other
  51 were midpoints in a single recovered gap spanning 99.296 seconds from
  first to last missed observation. Every provider reported event_old during
  every miss. All were observing with receipts inside the age limit. This
  identifies expired cached trade times, without proving no exchange trades
  occurred. Further work should compare native trade histories across gaps.
- The owner summary includes checkpoint totals, not the raw journal. The two
  window groupings differ at boundaries and agree on interval totals.

Run `python -m scripts.review_aud_gaps REPORT_PATH EXPECTED_SHA` from backend
to cross-check the counts offline. Exit zero indicates consistent diagnostic
inputs only. Keep the original acceptance verdict. No midpoint promotion,
provider exclusion, revised risk model or qualification change was approved.

## Isolated AUD comparison - 22 December 2026

[Study, safety evidence and reproduction](M3_SHADOW.md). No incremental
coverage demonstrated. Linux market success does not close the outstanding
Windows gate. Keep M3 open and active qualification unchanged.

## Windows owner verification - 23 December 2026

**Passed for revision e63edc3dc6943e999b9e311e4d1500f9683618b5.** The
supplied summary (SHA-256 prefix bc23236596d3d71b) identifies Windows
Python 3.12.2. The review reran assess, validate_paper and diagnose, matched
all 12 health totals across the six checkpoint windows and checked exits,
flags and resource records. Raw Windows journals and ledger were not supplied.

- All 900 scheduled polls in 1,800 seconds had aligned Kraken trades, usable
  AUD quotes, candles, microstructure, depth and reference coverage. Zero
  missed slots, conflicts or midpoint fallbacks. Primary quotes supplied
  844 polls (93.78%). Independent Reserve covered the remaining 56. A fresh
  backup book was present on 894 polls. This demonstrates backup quote
  coverage. All selected trades came from Kraken, so trade failover was
  untested in this interval. Both symbol archives passed with no missing
  internal trade IDs or minutes. All drills passed.
- All 27 matched trades reached the stream before REST. Median stream age
  was 130 ms, p95 was 699 ms and median lead was 12,896 ms. These measure
  feed timing. No exchange order was submitted.
- Controls passed. The fixed ledger paused after 61 decisions, rolled back
  at 121 and reconciled 180 fills, zero rejections and zero open inventory.
  Starting AUD 50 less AUD 3.85970580 including AUD 3.23875895400 of fees
  leaves AUD 46.14029420. This is a synthetic cost scenario.
- Peak working sets were 70,262,784 bytes for paper and 118,157,312 bytes
  for market. CPU times were 2.172 and 684.03 seconds respectively. Ledger
  size was 413,696 bytes and peak temporary market database 27,202,072 bytes.
  Maximum paper scheduling lag was 0.328 seconds and maximum market interval
  3.86 seconds. No reported async errors. Host-wide headroom is unmeasured.
- The previous failed Windows interval remains relevant. Preserve every
  threshold, the disagreement veto and observation-only isolation. This
  report neither authorises active changes nor closes M3.

## Extended public run - 23 December 2026

Fail for sustained availability. The Linux public worker started with the
same market and shadow sources as #30. All 1,800 slots over 3,600 seconds
were recorded. The final report matched the diagnostic journal and the
offline shadow comparison matched the follower byte for byte (private
journal SHA-256 prefix 9d2d25d64796219c). No fatal callback markers.
Archive quality, drills, depth, candles, microstructure, reference and
secondary availability passed. No concurrent paper test in this interval.

- Trade and usable quote coverage were each 1,669/1,800 (92.72%).
  Minimum counts were 1,710 and 1,711 respectively. Trades comprised
  1,652 Kraken and 17 CoinJar selections. Quotes comprised 1,584 primary
  and 85 backup selections. Raw fresh books numbered 1,708 and 1,750.
- All 131 misses (slots 1214-1344 inclusive) were vetoes. BTC Markets
  USDT-AUD trade 7010123343 at 1.5295 for 95.59785046 (1798008553531 ms)
  and OKX USDT-AUD trade 93662 at 1.5515 for 728.3274 (1798008518879 ms)
  spanned 143.837856 bp. Both native IDs, sizes, prices and timestamps
  matched independent reads of the public BTC Markets v3 market trades
  and OKX v5 history-trades endpoints. Neither price alone differed by
  100 bp from Kraken's initial 1.5391 trade. This shows why checking
  only against one central venue could mask a real cross-market conflict.
- OKX trade age was 298,769 ms at the last veto and 300,771 ms at the
  next poll. Kraken selection resumed when OKX expired. The regression
  uses refreshed receipts and rolling Kraken data to test the exact expiry
  boundary. No conclusion about which exchange was correct.
- Shadow support covered 288 trade-backed polls and no additional polls.
  Four retained two-sided liquidity on dual refresh at the next sample,
  214 lacked dual refresh, 60 lost support and 10 worsened. Fault audit
  rejected 1,440 interventions and suppressed 2,880 recovery samples.
  No missing follow-ups. Preserve the market failure independently.

Keep M3 open. Retain the full 100 bp range veto, 300-second lifetime and
all coverage gates. No provider removal, quote promotion or risk changes.
Further evidence should include multiple independent disagreement intervals
and executable depth at both extreme venues before considering a proposal.

### Paired book follow-up

[BTC Markets and OKX observations](M3_PAIRED_BOOKS.md) found no timed
sample meeting both size and spread checks and no overlap in fresh trades.
The prior one-hour failure remains open. No changes to acceptance gates.

## Independent one-hour follow-up - 23 December 2026

Linux public-only soak on the #33 market code with 250 ms depth sampling
target, a parallel shadow reader and an isolated BTC Markets / OKX observer.
The prior failed hour and this successful hour are separate evidence.

- Passed the market checks. All 1,800 slots were recorded. Aligned
  Kraken trades covered 1,798 (99.89%) and usable quotes 1,793 (99.61%),
  including 80 backup selections. No disagreement. All candles, depth,
  microstructure, reference and secondary checks healthy. Drills and archive
  quality passed. No fatal callback markers. No concurrent ledger or Windows
  run. The standard journal matched the final report, and offline replay
  matched the parallel reader exactly (shadow SHA-256 prefix 0ebc87e86ab9395c).
- Slots 1444 and 1445 used midpoints. Kraken trade 4934591 remained within
  five minutes but its receipt was 65,695 and 67,701 ms old. REST reported
  ReadTimeout with the stream observing. All four alternatives had expired
  event times. The same trade returned via REST 68,007 ms after the stream
  receipt. The regression preserves both the 65-second receipt boundary and
  the independent 300-second event boundary even after reconfirmation.
- Shadow support covered 302 trade-backed polls, zero additional polls.
  The offline audit rejected 1,510 injections and withheld all 3,015
  available follow-ups, with five beyond the end of the journal.
- Keep M3 open. This run cannot show whether the earlier disagreement
  reflected executable depth. See [paired studies](M3_PAIRED_BOOKS.md).
  Preserve the earlier failure, the Windows pass and all existing limits.

## Kraken REST recovery - 23 December 2026

The earlier two-poll receipt gap followed a REST read timeout. The
polling loop previously waited another 30 seconds after every timeout.
With a ten-second read timeout, that can put 40 seconds between starts.

After a successful REST acceptance, the first HTTP read timeout during
fetch now credits elapsed time toward the 30-second interval, leaving
at least five seconds after the timeout. This keeps request starts at
least 30 seconds apart. There is no overlapping retry. Startup errors,
subsequent timeouts, connect failures, validation errors and storage
errors retain full waits. HTTP errors respect both Retry-After formats
and existing floors before reading a body. Successful payloads are
bounded to 256 KiB. Cancellation during sleep leaves the worker stopped.

A failed request never updates a receipt. No change to the existing
65-second receipt limit, 300-second trade lifetime, 15-second quote limit,
25 bp spread limit or 100 bp disagreement veto. The receiver can still
expire while awaiting a valid response. Recovery must not be assumed.

### Isolated wall-clock check

In a temporary SQLite database two successful public Kraken requests
surrounded a deliberately injected ten-second read timeout. The third
fetch began 30.004 seconds after the second began. The response supplied
a fresh trade, the worker returned to observing and cancellation stopped
the worker. This is one controlled incident. It cannot establish whether
the previously observed network gap would have been avoided.

### M3 decision

The prior Windows test, completed Linux ledger runs, stop controls and
rollback evidence stand for their recorded revisions. One hour of market
evidence failed due to an actual spread between trades. The later passing
hour contained no equivalent veto. The recovery change only addresses
REST timing. Continue collecting adverse-market evidence with paired
books and retain the earlier failure. The shadow study remains isolated.
No provider promotion, strategy deployment or milestone closure.

### 2026-12-24 - Archive cutoff investigation

The five-minute Linux check failed despite 150/150 fresh AUD trade and
usable quote polls. Both archives missed only the candle opening at
1798017540000 ms. The old cutoff was 332 ms after its close, after
collector shutdown. Publication timing is a plausible cause. That run
remains failed because the missing observations cannot be reconstructed.

The diagnostic now measures the cutoff with feeds running. During the
first ten seconds of a UTC minute it allows collectors to run through
second ten. Replay keeps actual receipt times and covers the extra
arrivals without shifting the start or counting extra health polls.
A backwards clock or crossing another minute during this wait aborts
the check. The ten seconds are a bounded collection allowance, with no
guarantee of delivery. Missing candles still fail archive quality.

A two-minute Linux public smoke check passed both archives, 60/60
usable quotes (one backup), 57/60 fresh AUD trades and 57/60 healthy
candle polls. OKX was ready throughout and the separate Kraken
redundancy indicator was 0/60. This run ended outside the drain
interval and preceded the full-hour aggregate guard. It provides
limited smoke evidence only. The trade result sits exactly at 95%.

An initial induced-boundary harness moved only the archive clock past
the next close. The measured cutoff was still in the preceding minute.
Both symbols rejected the mismatched bounds as designed. This was an
invalid test setup. A regression now explicitly checks this rejection.

The corrected harness delayed the end of the polling loop after 30
samples to reproduce a cutoff 333 ms after close. After 9667 ms of
additional collection both archives had complete minutes and zero
internal trade gaps. Overall FAIL. No Kraken AUD quote was archived.
All 30 usable quotes came from backups, with 30 fresh trade polls.
This induced timing check cannot count as endurance evidence. Retain
the independent source requirement and investigate primary quote
availability over a longer unmodified run before closure.

### 2026-12-24 - Kraken quote reliability investigation

Use the existing market soak with --journal and optional --shadow-journal.
The status API adds quote_diagnostics for the current worker lifetime.
Frame counters include warmup, duplicate event timestamps, successful
publications, validated frames omitted by the two-second sampler,
acknowledgements and heartbeats. Retry causes distinguish no advancing
quote in 30 seconds from read timeout, connection, validation and
storage failures. The last reason and delay persist after recovery.
No heartbeat or omitted frame renews a quote. Cancellation clears the
sample and marks the worker stopped even during retry sleep.

Each measured checkpoint and final report includes kraken_quote_evidence.
Misses are grouped by state. A missing sample during close can occur
while the worker still reports observing. A skipped frame within both
age limits is counted for diagnosis only. This says nothing about
whether it could have passed persistence and disagreement checks.
Consecutive gap counts break on missing slots. Journal review reconciles
these totals against independent health and retry counts. Old journals
remain readable. The Windows summary flags missing polls and reviewed
five-minute checkpoint groups with zero raw Kraken freshness. Inspect
flags manually even after aggregate success. No new numerical gate.

From backend, replay a completed private shadow journal offline with
`python -m scripts.quote_evidence PATH`. Incomplete evidence is rejected.
Old journals report null for the unmeasured skipped-frame statistic.

| Shadow journal ID | Polls | Raw fresh | Fresh vetoed | Stale | No sample | Awaiting update | Retry |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1798006107329654103 | 1800 | 1708 | 124 | 86 | 1 | 0 | 5 |
| 1798012696115000935 | 1800 | 1713 | 0 | 74 | 2 | 1 | 10 |
| 1798070183378119137 | 30 | 0 | 0 | 0 | 0 | 19 | 11 |

Each row covers its own interval with no missed slots. The final row is
the earlier induced cutoff exercise. The incomplete 1797965510545978074
journal was rejected. The two longer captures mostly lost freshness
while an older sample remained present. Recovering a socket cannot
restore those seconds retroactively. A fresh vetoed quote is included
in raw freshness and excluded from usable coverage.

## 2026-12-24 - Linux endurance and fault recovery

These are separate runs on clean local trees matched to GitHub merges.
They must not be stitched into one continuous hour. Each wall-clock pair
runs a disposable public market worker with 250 ms depth sampling and a
separate synthetic paper ledger. No orders use the observed market feed.
All host checks retain their Windows requirement.

### Baseline after PR #35

Source tree 3499e82c7a037a402bb65c477e234c613d4fe0a4 corresponding to
merge e4c7aac4b9bb1ffeb6668d97f906361f8e2d5ada. Journal 1798070792263451649
matched the final market result exactly. Both worker exits were zero.
The market operational result passed. Independent assess returned only
host. No asynchronous callback errors. Both symbol archives passed
including every required minute, both AUD quote sources and no internal
trade ID gaps. The cutoff allowed 3,406 ms extra collection. Both symbols
passed all six outage drills each.

- 900/900 scheduled polls in 1,800 seconds. Maximum poll interval 2.072 s.
  Usable AUD quotes 895 (99.44%), comprising Kraken 777 (86.33% of all
  polls) and Independent Reserve 118. The longest raw Kraken gap was
  24 polls. The longest combined gap was five polls, all in the fifth
  checkpoint group. Backup books were fresh on 884 polls. The worker recorded four retries
  and recovered one expired opening snapshot on the same connection.
- 896 fresh aligned trade conversions, all Kraken. Four missed trade
  conversions and four unhealthy candle polls. Zero disagreements.
  All 25 matched trades arrived on the stream first. Stream age p95
  was 141 ms. No conclusion about independent trade failover.
- Paper validation passed with 180 fills and no open position. Starting
  AUD 50, final AUD 46.14029420, fees AUD 3.23875895400. Planned pause at
  61 and rollback at 121. Elapsed 1,800.128 s, maximum start lag 0.092 s
  rounded up. Paper and market CPU 0.718 and 100.8 s respectively.
  Peak resident sizes 60,993,536 and 134,623,232 bytes respectively.
  Ledger 413,696 bytes. Peak temporary market SQLite 31,330,304 bytes.

### Independent diagnostics exercise on the PR #36 worker

A separate Linux process ran only the instrumented QuoteFeed with temporary
SQLite for 1,500 seconds. Its 750 observations include startup. There were
633 fresh samples and 117 misses (83 observing, 32 retry, two starting).
Four no-progress retries and one connection timeout were recorded. Only
one missed poll had a fresh sampled-out frame. This is an observation
of a potential sampling loss, without proof it would have qualified.
Cancellation cleared the worker. This exercise cannot count as a full
market run or as corroboration from a different venue.

### Accelerated cost checks after PR #36

The 48 synthetic hours used three separate AUD 50 ledgers of 768
decisions each. Each scenario paused, resumed and verified with no
inventory. The 10 and 20 basis point fee settings per leg filled all
768 decisions and finished at AUD 33.53192192 and 19.71321344.
The 50 basis point scenario filled 342 and rejected 213 exposure-limit
and 213 short-sale attempts, ending at AUD 18.05196911. These deliberate
round trips measure accounting and cost sensitivity. They provide no strategy return estimate.

### Instrumented endurance after PR #36

Source tree 79a8b70e2b57ae943fe77316859dc9572d56fffc corresponding to
merge 123fae576932298ac10e599d79ae52ddd5f9d457. Market journal
1798072642678373628 matched the final JSON. Per-poll shadow journal
1798072642740773442 reproduced every Kraken gap counter. Both worker
exits were zero. No asynchronous callback errors. Independent assess
returned only host. The market operational result, 12 drills, archive
round trips and required minute and trade continuity checks passed.

- 900/900 scheduled polls in 1,800 seconds. Maximum interval 2.108 s.
  All 900 had fresh aligned AUD trade conversions. Kraken provided 888
  and CoinJar provided 12 while the primary trade was ineligible.
  No disagreements were observed. All 24 matched trades arrived on
  stream first. Stream age p95 was 440 ms.
- 896/900 usable quotes (99.56%). Kraken supplied 811 (90.11%) and
  Independent Reserve 85. Of 89 Kraken misses, 64 were stale, one
  lacked a sample, 17 were in retry and seven awaited an update.
  The longest sequence was 19 polls. Three no-progress retries and
  two expired snapshots with two same-connection recoveries were
  recorded. No miss coincided with a still-fresh sampled-out frame.
- Four consecutive missing usable quotes at zero-based slots 868-871
  coincided with an Independent Reserve ReadTimeout and Kraken retry
  or awaiting_update. All four still had a Kraken trade. A trade does
  not fill a quote gap. The existing independent liquidity study
  supported zero polls. Its reason counts were 552 no overlap, 237
  time skew, 89 missing book, 18 combined spread and four unavailable.
- Both control points (61 and 121), all 180 fills, fees AUD 3.23875895400,
  flat inventory and AUD 46.14029420 ending cash reconciled. Ledger
  413,696 bytes. Paper elapsed 1,800.203 s and maximum lag under 0.437 s.
  CPU paper 0.829 s and market 112.43 s. Peak resident sizes 61,009,920
  and 142,462,976 bytes. Peak market SQLite size 32,649,216 bytes.

### Acceptance decision

M3 remains open. Neither Linux interval updates the Windows evidence
for PR #30. These runs demonstrated backup selection and recovery but
did not reproduce the earlier disagreement. Investigate simultaneous
timeouts and quote inactivity, compare adverse-market intervals, and
review the current Windows host before requesting milestone closure.
The [isolated Kraken study](M3_KRAKEN_OBSERVATION.md) found a price
ordering issue and no extra coverage from the same venue's book.
No active qualification, risk limit, trading or learning changes.

### 24 December 2026 - Simultaneous quote outages and recovery

The new overlap section of kraken_quote_evidence separates a missing
quote from a fresh quote rejected on disagreement. Count each scheduled
observation actually collected exactly once as usable, primary fresh
but vetoed, backup alone fresh but vetoed, or neither fresh. If no
source is fresh, count the poll as an absence even if trades disagree.
Fresh trade conversions never receive quote credit. A skipped slot
breaks a sequence. The first subsequent observation of a fresh source
is classified by the selected source or as vetoed, with no claim about
the exact recovery time between polls.

Offline replay of eight completed shadow journals reproduced these cases.
The interrupted capture remained ineligible.

| Journal | Primary fresh vetoes | Backup-only vetoes | Neither fresh | Longest absence in polls |
|---|---:|---:|---:|---:|
| 1798006107329654103 | 124 | 7 | 0 | 0 |
| 1798012696115000935 | 0 | 0 | 7 | 4 |
| 1798072642740773442 | 0 | 0 | 4 | 4 |

In the last two rows all 11 absence polls still had an aligned trade and
a backup read timeout reported. The later interval returned to Independent
Reserve at slot 872 and Kraken at 875. Coincidence does not prove causality.
The offline test drives both workers and real SQLite through expiry,
heartbeats, a no-progress retry, a backup timeout, an expired snapshot,
separate recoveries and a disagreement. Both variants pass with and
without a reference trade. Recent activity in the same venue does not
extend the lifetime of a quote. No feed, retry or qualification rule changed.

### Windows owner evidence on PR #37 and timing follow-up

The supplied Windows Python 3.12.2 summary for main
61744b7c879c869f49b8e7286534f0a96d090678 passed the existing aggregate
requirements. Summary SHA-256 as received in the pasted attachment
b7943b7ed1913196874088ebd26e443d5522e95ca6ae9a9c8460e3420e06b72c.
Reapplied assess, validate_paper and quote checks, and reconciled the
checkpoint totals. Both workers, the controls and the owner runner
exited zero. No asynchronous errors were reported. The owner runner
compared its journal with the final result locally. Only the summary
was supplied for this review, so the raw ledger and journal could not
be independently replayed here.

- Paper completed 180 decisions and fills over 1,800.391 seconds,
  maximum start lag 0.25 seconds. Pause at 61 and rollback at 121.
  AUD 50 to 46.14029420, flat, with fees of 3.23875895400 included in
  the realised loss of 3.85970580. This synthetic cost exercise gives
  no estimate of returns from a trading strategy.
- Market collection lasted 1,800 seconds with 897 of 900 slots observed
  (99.67%). The market_missed_slots review flag is justified. Maximum
  collection 2.609 seconds and maximum observation interval 4.578 seconds.
  All 12 reference drills and both archive checks passed. No unrepaired
  trade gaps or final candle gap flag. This run cannot establish continuous
  Windows sampling.
- Usable quotes at 897 of 897 observed polls. Kraken was fresh on 841
  (93.76%). Independent Reserve covered the other 56. Kraken misses
  comprised 41 stale, 10 retry, four awaiting an update and one missing
  sample. Twelve sequences, longest 15 polls. Two misses coincided with a
  fresh sampled-out frame. Its eligibility is unknown. No disagreement.
- 885 of 897 aligned trade conversions (98.66%), all Kraken. Minutes
  10 to 15 had 138 of 150 (92%), three midpoints and nine unavailable.
  The report separates nine symbol availability or alignment failures
  from three polls without any fresh trade. The gap closed. Checkpoint
  boundaries and elapsed-time buckets differ. Neither identifies the exact
  skipped slots. All 21 matched trades arrived via the stream first.
  Negative median stream age (-38 ms) warrants clock review before
  interpreting one-way delay.
- Paper and market peak working sets were 69,890,048 and 119,492,608
  bytes. CPU times were 1.9375 and 696.02 seconds. Ledger 413,696 bytes,
  peak temporary market database 26,133,024 bytes. These process metrics
  do not establish total host headroom or identify the slow phase.

### Reading poll_timing on subsequent runs

The final market result adds local elapsed times in milliseconds for the
six status reads including decoding, reference drills, total collection,
database file scan, optional journal and shadow writes, and work after
collection. Timings use the monotonic clock. Maxima can belong to different
polls. Collection and post-collection totals include substeps, so do not
sum all fields. The phase names identify where a delay was observed.
They cannot establish an exchange outage or explain the earlier run.

Slot numbers start at zero. skipped_after_work counts slots passed by the
scheduler after the preceding work. skipped_at_wake counts additional slots
lost when the next wake was observed late. Their sum should equal
missed_slots. Inspect the first eight gap groups for previous_ms, previous
and next slot numbers and wake_lag_ms. A terminal group has no resumed
slot. omitted_missed_slots counts additional skipped slots without detail.
No extra market queries or per-poll file writes. Existing safety, sampling
and acceptance criteria are unchanged.

M3 remains open. Review these timings on a new Windows interval, check
clock synchronisation and compare weak and adverse market intervals before
requesting closure. Keep the earlier failed and interrupted evidence.

For fractional clock starts the scheduler now checks the actual absolute
deadline when deriving a slot. In offline testing, subtracting 0.1 from
4.1 rounded just below four seconds and assigned an on-time sample to
slot 1 twice. The corrected assignment is slot 2. A late wake still skips
past slots. No prior run has been credited with extra observations.

### Consistency checks for Windows sampling evidence

The current Windows runner requires poll_timing and reconciles the slot
totals with the two-second schedule, the per-minute checkpoints, the
recorded gaps and the number omitted from the detailed list. Timing
durations must be finite and nonnegative. Phase measurements must fit
their parent intervals and maxima. Wake delays and slot numbers must be
consistent. The existing journal duration bound applies to the final
assessment as well. A final read crossing the duration boundary cannot
add an extra partial checkpoint at the same boundary.

Historical summaries with no timing data retain their original status
when their supplied fields are consistent. Missing attribution remains
unknown. The #37 summary still passes historical assessment with three
missed observations. It cannot stand in for evidence from a newly
instrumented run. The existing aggregate availability gates and missed
slot review flag are unchanged.

### What appears on the Windows screen

While the two checks run, the controller reports elapsed minutes and
which tasks it is still waiting for about every five minutes. This timer
includes startup and final checks. A progress message only means the
controller is waiting. Leave the PC awake until the report is ready.
There are no additional price requests or reads of active evidence files.

The final console summary separates scheduled checks, actual observations,
usable quotes, source selection and matching trades. For example, 897
usable quotes in 897 observations can coexist with three missed checks
out of 900. A quote shows available prices. A trade is a completed
exchange. A report with missing checks cannot prove uninterrupted coverage.
The summary distinguishes work overruns from late starts without guessing
a cause. The machine-readable report remains the record for review.

### 24 December 2026 - Instrumented 30 minutes on PR #40

Pinned main aa903003354b550f3cdb71ac394384b6bfa01f89, Linux, temporary
SQLite and 250 ms depth sampling. Soak journal 1798077693587181244 matched
the final JSON. Shadow journal 1798077693588848833 reproduced every primary
quote counter. Both workers exited zero, without asynchronous errors.
Review with the newer schedule checks passed. The independent Windows
assessment returned only host. No owner-host claim.

- Market collection covered 900/900 slots in 1,800 seconds. Maximum
  observation interval 2.089 seconds, collection 101.257 ms, wake delay
  5.582 ms, shadow write 219.552 ms, post-collection work 219.772 ms.
  No missing slot. All 12 drills passed. Verified 26,786 BTCUSDT events
  and 18,453 ETHUSDT events with the required archive continuity.
- All 900 observations had usable AUD quotes. Kraken provided 827
  (91.89%) and Independent Reserve 73. Of the 73 primary misses, 54 were
  stale with heartbeats and no new published or sampled-out update.
  Three lacked a sample and 16 were retries. Ten of 13 missing-quote
  sequences returned on the same subscription. Three involved retries.
  The longest sequence spanned 14 observed polls.
- 897 aligned trades (821 Kraken and 76 CoinJar), three symbol or
  alignment misses, no disagreements and no midpoints. All 20 matched
  trades arrived by stream first. The 95th percentile stream age was
  154 ms. The isolated comparison supported 184 trade-backed polls and
  zero additional polls. All 920 injected faults were rejected. The
  audit checked 1,825 subsequent samples with zero violations. Fifteen
  potential follow-ups were beyond the data.
- The parallel [Kraken comparison](M3_KRAKEN_OBSERVATION.md) overlapped
  part of this run and included one no-progress reconnect with available
  same-venue observations elsewhere. No operational policy changed.
- Paper validation and separate read-only ledger replay passed. 180 fills
  and no holdings after pause 61 and rollback 121. AUD 50 to 46.14029420,
  fees 3.23875895400, elapsed 1,800.187 seconds and maximum lag 0.100
  seconds rounded up. Ledger 413,696 bytes. Paper and market CPU 0.889
  and 115.45 seconds, peak resident memory 60,817,408 and 137,977,856
  bytes. Peak temporary market database 31,510,528 bytes. This synthetic
  exercise is separate from the public feeds.

### 24 December 2026 - Repeat on PR #44

Linux main a65fb631c6f0a475022eff4204aa512ca5f65e14. Fresh source tree,
temporary SQLite, public market and separate paced paper workers launched
after both #40 workers had exited. Used the normal owner worker commands
with the 250 ms depth target. The Windows platform guard remained intact.
The separate controller observed both futures and emitted five-minute
updates. This second run had no optional per-poll shadow writer.

The final market JSON matched journal 1798079542674171447. Reconciled
every checkpoint and the new timing evidence. Both workers exited zero
with no asynchronous errors. The market operational checks, 12 drills and
independent paper review passed. The separate Windows assessor returned
only host. BTCUSDT (25,511 events) and ETHUSDT (17,155 events) archives
replayed with complete internal minutes and trade IDs.

| Measurement | PR #40 | PR #44 |
|---|---:|---:|
| Seconds sampled in this interval | 1,800 | 1,800 |
| Actual / scheduled observations | 900 / 900 | 900 / 900 |
| Usable AUD quotes | 900 | 900 |
| Kraken quotes | 827 (91.89%) | 799 (88.78%) |
| Independent Reserve selections | 73 | 101 |
| Aligned AUD trades | 897 | 900 |
| Longest interval between observations | 2.089 s | 2.065 s |
| Maximum collection duration | 101.257 ms | 73.066 ms |
| Maximum scheduler wake delay | 5.582 ms | 1.434 ms |
| Market process CPU time | 115.45 s | 103.23 s |

On #44, Kraken had 77 stale observations, 22 in retry and two with no
sample. Fourteen gaps, longest 15 polls. Five misses coincided with a
recent sampled-out frame of unknown eligibility. Independent Reserve
covered all 101. The weakest checkpoint interval, minutes 20-25, had
112 primary quotes and 38 backup selections. All 900 aligned trades were
Kraken. No midpoint selection or disagreement. All 26 matched trades
arrived first by stream, with 95th percentile stream age 156 ms.

Separate synthetic exercise on #44, AUD 50 to AUD 46.14029420, 180
fills and no open position. The committed ledger verified read-only,
including the pause at 61 and rollback at 121. Fees AUD 3.23875895400.
Elapsed 1,800.125 s and maximum start lag below 0.085 s. CPU 0.810 s.
Ledger 413,696 bytes. Peak resident memory for paper and market was
60,731,392 and 126,615,552 bytes. Peak temporary market database
30,978,048 bytes.

The intervals are separate. They do not prove an uninterrupted hour or
a performance improvement on Windows. Market conditions, event volume
and shadow writes differed. Lower processing times in the second run
cannot establish a causal effect. Both passed the existing combined
quote and trade thresholds. Neither established sustained primary-only
coverage above 95%. Retain the archived adverse-market failure and the
previous Windows review flag. No change to any source, risk threshold,
learning or trading permission follows from this evidence.


### Windows owner evidence on PR #46

On 25 December 2026 (Brisbane) the summary from Windows, Python 3.12.2,
matched main `d48a23c8c6f386a4a5a23d178f4a3a3e30419adc`. SHA-256 of the
supplied text was `ed5ea2ce700fb1e55ac3149c5592e28d3d8cb80ff7470396c1ec8a89b3adb830`.
This identifies the received bytes only. Clipboard line endings can change
the digest. Controls, runner and both workers exited zero, with no recorded
callback errors, failures or review flags.

| Windows observation | PR #37 | PR #46 |
|---|---:|---:|
| Samples collected / scheduled | 897 / 900 | 900 / 900 |
| Longest interval between samples | 4.578 s | 3.203 s |
| Slowest collection | 2.609 s | 1.250 s |
| Market process CPU time | 696.02 s | 385.27 s |
| Usable AUD quotes | 897 / 897 | 900 / 900 |
| Kraken fresh | 841 (93.76%) | 839 (93.22%) |
| Independent Reserve selected | 56 | 61 |
| Aligned trades | 885 (98.66%) | 892 (99.11%) |

- Over 1,800 seconds, no skips after work or at wake. Maximum wake delay
  was 32 ms. The slowest status request was the safety check at 1,203 ms.
  Maxima may occur at different times. The two Windows intervals differ
  in workload. Neither causality nor future scheduling is established.
- The 61 Kraken misses covered 14 sequences, longest 11 samples. There
  were 53 stale, seven retry and one without a sample. Two no-progress
  retries. Four misses coincided with recent skipped frames. Their
  eligibility is unknown. There were no disagreement vetoes. Kraken
  alone remained below the 95% research target.
- Selected trades came from Kraken (864) and CoinJar (28). In the final
  elapsed-time bin 142/150 qualified (94.67%). Eight checks used a
  midpoint when all five providers were observing but their trade events
  were too old. One closed gap spanned 14 seconds between the first
  and last affected samples. All 17 matched trades arrived on the stream
  first. Median recorded stream age was 46 ms and p95 was 84 ms. These
  values do not verify clock synchronisation.
- All 12 reference recovery drills passed. The two archive summaries
  reported 34,441 BTCUSDT and 17,320 ETHUSDT events, 29 complete minutes
  each, and zero missing internal minutes or trade IDs. This does not
  establish a complete tick history. Peak temporary database 32,268,288
  bytes. Peak working sets were 125,448,192 bytes for market and
  70,717,440 bytes for paper.
- The separate AUD 50 synthetic exercise completed 180 fills in
  1,800.406 seconds with 0.25 s maximum start lag. Pause after 61,
  rollback at 121. Ending cash AUD 46.14029420 with no position.
  The AUD 3.85970580 loss includes AUD 3.23875895400 in fees. The
  prescribed trades test costs and accounting and cannot predict
  strategy returns. Paper CPU 2.203125 s and ledger 413,696 bytes.

#### Offline summary review

From backend use the local path to the summary and the independently
recorded revision for that run. This example applies to the #46 interval.

```powershell
python -m scripts.review_owner_m3 .\logs\owner-summary.json --commit d48a23c8c6f386a4a5a23d178f4a3a3e30419adc
```

This read-only check expects the current Windows summary with timing
evidence. It rechecks the accounting totals, controls, sampling, market
assessment, quote counters, archive metadata, review flags and all six
checkpoint deltas. A zero exit means the reported pass is consistent.
Read any review flags and weak intervals separately. A nonzero exit
means the pass could not be confirmed. Preserve failed and older reports.
Do not edit them or combine them to meet a threshold.

The first checkpoint includes the first observation in the next elapsed
bin. Each subsequent boundary except the end follows the same rule.
Consequently the last checkpoint delta on #46 shows 141/149 trades while
the final elapsed bin shows 142/150. Both sum to 892/900 across the run.
The first stream update delta is unknown because the counter includes
warmup. The original runner checked the journal locally.
A shared summary cannot authenticate its inputs or replay private records.

### Diagnosing a failed reference drill

Each five-minute period simulates a primary price outage separately for
BTCUSDT and ETHUSDT. It hides the primary from an isolated copy of the
selection policy for ten seconds. The service continues monitoring all
venues normally. This exercise is separate from AUD quote availability.
A high percentage of samples with a ready backup cannot overturn a
single failed drill.

For new runs the five-minute progress record retains the cumulative
pass list and names the failed symbols in `failed_drills_this_period`.
Use the final `reference_drills` for all periods, including the last.
Three successful fallback observations, no unavailable observations and
primary recovery in 5 to 30 seconds remain required. Check these fields
in order.

1. `armed_ms` is when the isolated policy had a primary and an eligible
   backup. A null value means the exercise could not start.
2. `first_unavailable` records the first failed sample while the primary
   was hidden. It includes milliseconds since arming, the decision
   reason, the service assessment of each backup and the isolated
   policy's assessment before this decision. They can differ because
   their histories differ. A missing input to the drill can coexist
   with an old trade in the service. The ages at the drill check are
   signed milliseconds. Null means no timestamp was available.
3. `restore_ms` marks the first sample after the simulated outage and
   `recovered_ms` marks the first subsequent primary selection. Both use
   milliseconds from the run start. Their difference is the recovery
   duration. A null first failure record does not establish a pass.
   Inspect the number of fallback samples and the recovery time as well.

A single snapshot cannot explain every unavailable sample. Preserve
the aggregate reasons and original verdict. Older runs have no snapshot.
Never infer the precise failure time or a particular venue's state at
that instant from a period total.

### Abrupt paper process exit

Run from the locked backend environment. The first command checks the
transaction boundaries without deliberate delays. The second repeats
the same synthetic exercise over 30 real minutes.

```powershell
python -m scripts.paper_crash
python -m scripts.paper_crash --paced
```

Each command generates its own inputs and temporary SQLite database.
It accepts no database path or market connection. The parent starts a
fresh process for each attempt. During the first three attempts the
child exits abruptly without running Python exception handlers or
closing its open connection normally. Only the disposable child exits.

| Exit point | Last committed decision required |
|---|---:|
| After updating the balance but before inserting entry 61 | 60 |
| After inserting entry 121 but before committing the transaction | 120 |
| Between the commit of entry 150 and the start of entry 151 | 150 |
| Normal completion | 180 |

The parent checks SQLite integrity, the saved position in the ledger
and every sequence number after each exit. Recovery replays the same
inputs and checks the committed records before proceeding. A fresh
connection then verifies the final ledger and independently checks all
180 simulated fills, cash, costs, holdings and realised profit or loss.
Paced mode keeps the original ten-second slots across restarts.

The temporary ledger is deleted on completion. The process test covers
abrupt loss of an individual writer while the parent and operating
system stay up. Host power loss, disk damage, PostgreSQL server failure
and Windows acceptance are separate concerns. No trading service runs.

### Sampling stress checks on 25 December 2026

A developer experiment used a deterministic clock and random seed 46.
Five hundred virtual 30- or 60-minute intervals sampled work durations
of 5 to 1,250 ms, post-collection work up to 16 ms and wake delay up
to 32 ms. These synthetic ranges include the maxima in the #46 Windows
summary. No reconstruction of the original timing distribution is possible
from maxima alone.

A second set of 500 virtual intervals injected occasional longer delays,
including 2.609-second work and wake delays up to 30 seconds. An independent
schedule of absolute deadlines checked the slot index and attributed
missing deadlines to completed work or late wake. The timing reader
reconciled every minute checkpoint and the bounded gap logs.

| Virtual workload | Scheduled | Collected | Skipped after work | Skipped at wake | Checkpoints |
|---|---:|---:|---:|---:|---:|
| Within modelled timing ranges | 685,800 | 685,800 | 0 | 0 | 22,360 |
| Injected delays | 678,600 | 530,888 | 57,225 | 90,487 | 22,120 |

Four representative cases are part of the backend suite. Run
`python -m pytest tests/test_soak_timing.py` from backend. Counting
intentionally missed slots correctly is the objective of the fault
experiment. These counts do not extend the Windows interval or grant
any additional market coverage.

### Paced abrupt exit results on 25 December 2026

Two separate Linux processes ran the quick test's transaction plan at
ten-second intervals, each using its own temporary database. The
development run took 1,800.116 s. The version with the parent guard and
bounded interruption cleanup merged in PR #51 took 1,800.128 s. The
latter script's SHA-256 was
`85490604065c017f0405b5d2c5249b46a548f3ec8145c6bae30898797aca7bd2`.

Both recovered exactly 60, 120, 150 and 180 committed records at the
respective boundaries. Both ended with 180 fills, no rejections and
no remaining inventory. The same AUD 50 starting cash yielded the
expected AUD 46.14029420 balance. Fees of AUD 3.23875895400 were
included in the AUD 3.85970580 realised loss. The runs overlapped in
wall time. They exercise restart safety on synthetic inputs, provide
no evidence about strategy returns and do not combine into a longer
interval.


### One uninterrupted hour on PR #46

On 25 December 2026 (Brisbane), Linux ran the unchanged market code from
`d48a23c8c6f386a4a5a23d178f4a3a3e30419adc`. The market, per-poll AUD and
separate Kraken journals were 1798161256410432712, 1798161256414650212
and 1798161263948828009. The isolated paper crash tests overlapped part
of the hour. No worker restart or merging of intervals. This run predates
the first-loss diagnostics added by PR #49.

**Operational failure.** The market worker exited 1 and the paired
capture exited 0. The ordinary data checks passed. Only 23 of 24
reference outage drills passed. The final journal matched the worker
report. The 61 journal records, timing, source counters, drill arithmetic
and archive evidence reconciled. No fatal callback diagnostics.

| Measurement | Result |
|---|---:|
| Scheduled observations over 3,600 s | 1,800 / 1,800 |
| Longest sample interval / collection | 2.109 s / 0.122 s |
| Market CPU time / temporary database peak | 207.97 s / 57,475,072 bytes |
| Usable AUD quotes | 1,800 / 1,800 |
| Kraken / Independent Reserve selections | 1,514 (84.11%) / 286 |
| Recent aligned AUD trades | 1,754 (97.44%) |
| Reference available / backup ready for both symbols | 1,800 / 1,796 |
| BTCUSDT / ETHUSDT replayed events | 62,792 / 36,669 |

Both archives reported 59 complete required minutes and zero missing
internal minutes or trade IDs. No depth sequence gaps or resyncs were
reported. These counters cannot establish completeness between samples.

#### ETHUSDT outage in the first five minutes

The simulated loss armed 4 ms into the interval. The isolated exercise
had four no-fresh-price results and no successful fallback. Primary
recovery took 5,999 ms. Timely recovery cannot override the missing
fallback. In the same five-minute period the service recorded 137 stale
Kraken trades by sample, four stale OKX receipts and four samples with
neither eligible. This accounts for all four service coverage misses
in the hour. The aggregate report cannot establish exact alignment
with the simulated loss or the cause of the delayed updates. BTCUSDT
always had an eligible backup.

A synthetic regression aged the two venues independently and reproduced
four failed fallback observations followed by normal recovery. Retain
all vetoes. A future run with #49 can distinguish the first failed
drill observation from the contemporaneous service status. Prioritise
determining whether the issue repeats during quiet markets or transport
delays before proposing any source or policy change.

#### AUD trade and liquidity review

Kraken supplied 1,712 selected trades by sample, Independent Reserve 32
and CoinJar 10. No disagreement recorded. The three gaps accounted for
46 midpoint selections. Two lacked independent corroboration and 44
had no recent trade on any of the five monitored feeds. The 35-40
minute and 55-60 minute windows had 136/150 and 120/150 qualifying
trades. The final 30 consecutive checks lacked a suitable trade,
spanning 58 seconds from first to last affected sample. The capture
ended before the gap closed.

The isolated liquidity comparison reported support at eight of 46
trade gaps by sample. None had confirmation on the next observation.
There were 262 intervention targets, 1,310 injected faults, 2,620
recovery checks and no violations. This does not qualify any price for
an order. See the [paired quote analysis](M3_KRAKEN_OBSERVATION.md#one-hour-comparison-on-25-december-2026).
Retain the failed operational verdict, no monetary orders and no change
to qualification or risk controls.

## Recheck simulated primary outages

From backend, use either a completed 30-minute Windows summary or the
market worker's final 30- or 60-minute JSON. Do not use a checkpoint
or merge intervals. The command reads only the local file.

```powershell
python -m scripts.review_drills "logs/owner-summary.json"
```

- Exit 0 means the recorded drills reconciled with no drill failures.
  Exit 1 identifies failed exercises within consistent evidence.
  Exit 2 indicates insufficient or inconsistent evidence. None of these
  codes can establish acceptance of the entire market or paper run.
- Each five-minute period has one simulated primary loss per symbol.
  Require at least three successful fallback reads, no unavailable
  decisions and measured recovery in 5 to 30 seconds. Recompute this
  result from the original counts. In detailed reports, verify the
  first lost read, service qualifications and recovery timeline where
  present. Prevention of live orders remains a separate safeguard.
- The service counts every sampled observation. A drill hides the
  primary only during its exercise. A gap in backup readiness outside
  a drill can therefore coexist with passing drills. A service poll
  and the simulated decision can also rely on different agreement
  histories. Counts constrain overlap between symbols but cannot prove
  every event's timing, file origin or the cause of an interruption.

For example, a 900-poll Linux check on #44 had three observations
without a ready backup for at least one symbol and all drills passed.
The one-hour #46 check had four such observations and a failed ETHUSDT
drill in period 1. The older report lacks the first-loss detail needed
to align those events exactly. Retain each original result.

## Interrupted hour and reconnection

The Linux hour on `c0d2f06931cdb59e42b2a2d893980435d0eef1c6` stopped
at the 46-minute checkpoint. The execution environment reported a
blocked request to Independent Reserve. No final market report or normal
worker exit record was produced. The journal and Kraken replay tools
rejected their partial files. No service outage can be inferred from
this interruption. Do not resume this interval or count it as a pass.

| Last minute checkpoint | Observed counts only |
|---|---:|
| Collected / missed to that point | 1,381 / 0 |
| Usable AUD quotes | 1,372 |
| Kraken / Independent Reserve selected | 1,098 / 274 |
| Recent aligned AUD trades | 1,344 |
| Both symbols had at least one eligible backup | 1,381 |
| Completed exercises at the preceding five-minute boundary | 18 of 18 passed |

Slots 372 and 373 had expired Kraken quotes while the independent book
reported a read timeout. At slot 372 the Kraken diagnostic also saw a
recent update excluded by recording cadence. Its eligibility is unknown.
The last confirmed trade gaps included missing corroboration and periods
without a recent trade. The complete hour and archive checks remain
unverified.

During the subsequent connectivity check the public Kraken time endpoint
and Independent Reserve order book both returned HTTP 200. The exchange
clock check and the existing AUD book freshness check passed. This
establishes reachability at the time of the requests only.

### Corrected candidate

The planned #55 test waited for the missing predecessor result. It did
not begin. Start fresh on #60, `f5483bdb99ca219a50903000dc5d4fefa2a0c0bf`.
There were no changes from #55 to #60 to application code, the collector,
drill logic, owner gates, paced ledger or Kraken capture. Keep the Linux
and Windows verdicts separate. Only a completed Windows run against a
reviewed current main revision can supply updated owner-host evidence.

A separate offline SQLite replay used 7,079 quote observations from
three completed earlier journals. Each interval used its own database.
The 991, 537 and 519 distinct keys retained their first receipts.
A deliberately conflicting bid quantity for every key was rejected.
All 36 explicit reopen checks recovered the original records. This is
evidence of storage integrity only. The conflicting quantities were
injected and do not establish why the earlier provider gaps occurred.

## Recovery from the interrupted paired check on PR #60

The six-minute checkpoint on #60 had 181 observations. The workspace
blocked a public BTC Markets request before final reports were written.
A later request succeeded. This interruption cannot establish a venue
failure. No samples from this run count towards a completed interval.

The original private SQLite file still had 41 committed entries,
AUD 40.12427860 cash and 0.06 simulated BTC. On a disposable copy,
resuming produced 180 entries identical to a fresh deterministic replay,
including every original entry. A second copy stopped at entry 41,
rejected resume after reopening and retained the same 41 records.
The original file was unchanged. This verifies recovery separately
from the wall-clock requirement.

### Repeat cost stress on PR #61

`python -m scripts.paper_endurance --hours 48` used 48 **synthetic**
hours per scenario, 768 decisions and separate AUD 50 balances. It
paused, reopened and checked each ledger. All ended without holdings.

| Fee on each modelled leg | Filled | Rejected | Fees AUD | Ending AUD |
|---|---:|---:|---:|---:|
| 0.10% | 768 | 0 | 13.81870487040 | 33.53192192 |
| 0.20% | 768 | 0 | 27.63741358080 | 19.71321344 |
| 0.50% | 342 | 426 | 30.76823229300 | 18.05196911 |

The highest-cost scenario rejected 213 purchases at the exposure limit
and 213 sales without holdings. Rejected orders limit the amount of
activity and fees. The fixed-price exercise deliberately incurs costs.
It provides no forecast of strategy profits.

## Paired Linux evidence on PR #61

**Passed for this interval.** Linux with Python 3.12.16. Pinned
[main after #61](https://github.com/ChrisTheITstudent/AutoTrader/commit/c9ebaf17d37456ec30329c4a9495ad68ea85700d).
Verified all 137 backend files against the reviewed tree, the three
workers' original exit records, zero fatal callback markers, and the
unchanged evidence files. Market journal 1798182822776883463 matched
the final report. The shadow and isolated Kraken files were
1798182822778496706 and 1798182837571452210. No reuse of #60 samples.
The stricter #62 drill review and #63 gap report ran offline. The
Windows assessment reported the Linux host as its sole exception.

| Measured during 1,800 seconds | Result |
|---|---:|
| Collected / scheduled / missed | 900 / 900 / 0 |
| Usable AUD quotes | 895 (99.44%) |
| Kraken / Independent Reserve selected | 791 (87.89%) / 104 |
| Both quotes fresh / Kraken only / backup only / neither | 737 / 54 / 104 / 5 |
| Aligned trades | 898 (99.78%), all Kraken |
| Depth healthy / backup ready for both symbols | 893 / 898 |
| Outage tests passed | 12 of 12 |
| BTCUSDT / ETHUSDT events replayed | 41,043 / 24,780 |

Both archives verified 30 full required minutes with no missing internal
minutes or aggregate trade IDs. One depth resynchronisation followed
depletion of the known book range. There were no depth sequence gaps or
unrepaired trade gaps. The first five-minute interval had 148/150
matching trades. Two symbol inputs were unavailable or unaligned.
The other five intervals each had 150/150. No disagreement or final
open trade gap was observed.

### Where backup coverage was weak

- **ETHUSDT.** Across 900 observations both venues were eligible
  at 193, OKX alone at 703, Kraken alone at two and neither at two.
  Both uncovered observations fell in the first five minutes. Kraken
  had 705 expired trades and OKX four expired receipts. BTCUSDT always
  had an eligible backup. All 54 simulated fallback decisions used OKX.
  Primary recovery took 5,997 to 6,001 ms. The exposure behind #46 can
  recur even when every sampled drill passes.
- **AUD quotes.** At slots 160-162 and 284-285 the Kraken price
  expired while connected. Independent Reserve reported a non-advancing
  book timestamp. Its saved book remained within age but ineligible
  during retry. A matching trade was available at each observation.
  Independent Reserve restored quote coverage first on both occasions.
  The final 11 checks relied on the backup. Removing 40 more usable
  observations would reduce coverage to exactly 95% and fail the gate.
- **Kraken diagnostics.** Across the whole run 90 expired observations
  showed heartbeats without quote progress, 15 were in retry and four
  lacked a sample. The concurrent same-venue comparison covered 894
  observations. None of its four recording schedules gained a matched
  quote during the five unusable slots. Keep both age limits and the
  existing recording cadence.
- **Independent challenge.** The parallel liquidity screen supported
  123 observations with a trade and added none at the two missed
  trade conversions. It rejected 615 injected faults and completed
  1,230 follow-up checks without violations. A separate SQLite replay
  preserved the first receipts for 710 quote identities across 1,781
  samples and nine explicit reopen checks. All injected quantity
  conflicts were rejected.

The repeatable offline backup test uses a stale primary price and
substitutes a duplicate, an older timestamp, a changed price at the same
timestamp or a wide book at that time. Each case runs with and without
a trade. The recent stored backup remains unusable through three checks.
A later advancing book restores coverage. These cases demonstrate the
safety response. The historical feed error does not identify which
response occurred.

### Ledger and resource checks

All 180 scheduled synthetic decisions reconciled after the pause at
61 and rollback at 121. The final balance from AUD 50 was AUD
46.14029420 with zero holdings, AUD 3.23875895400 in fees and AUD
3.85970580 in losses. A fresh replay matched every entry. On five
separate copies, a missing internal row, altered entry, wrong sequence,
wrong checkpoint balance and missing final row each blocked both
verification and resume. Originals were preserved.

The paper test took 1,800.155 s with a maximum start delay of 0.106 s
rounded up. CPU usage was 0.775 s for paper and 121.5 s for market.
Peak paper resident memory was 61,112,320 bytes. Ledger size was
413,696 bytes and the temporary market database peaked at 34,988,032
bytes. Longest market interval was 2.086 s and longest collection was
0.094 s. The paired Linux collector did not record peak market process
memory. Review both peaks on Windows. The market stream and the
synthetic settlement exercise were independent.

In another independent, paced 1,800.102-second exercise, three forced
process exits left 60, 120 and 150 committed entries respectively.
After the last restart all 180 entries reconciled. Fills, rejections,
cash, fees, cost basis and positions matched the paired exercise. These
are simulated crash recoveries using disposable storage.

## Windows owner check on PR #63

The strict reviewer confirmed the owner's Windows 3.12.2 summary for
`3a102b780b499ffad7263e9c8ec35cd6adeb41f3`. Both worker exits,
control and runner exits and fatal callback counts were zero. No
review flags or weak five-minute intervals. The summary was checked
offline. Private raw Windows files remained on the owner host.

- All 900 observations ran. Kraken supplied 736 quotes and Independent
  Reserve supplied 161. Combined coverage was 897/900 (99.67%).
  Three consecutive observations lacked a fresh quote before the
  backup recovered. Every observation had an aligned trade. No
  disagreement occurred. The combined result depends on the backup.
- All 12 outage exercises passed. OKX supplied all 54 fallback
  decisions. Both symbols had an eligible backup on every check.
  The archives verified 77,123 BTC and 47,110 ETH events with 29
  required full minutes each.
- All 180 simulated decisions settled. AUD 50 finished at AUD
  46.14029420 without holdings. The longest market interval was
  2.5 seconds. Peak working sets were 70,914,048 bytes for paper and
  146,219,008 for the market collector. No additional owner test
  is requested.

## Extended check after the paired pass

The last complete minute checkpoint of the first #61 hour reported
1,171 observations at minute 39, with 1,165 usable quotes and 1,166
aligned trades. The workspace blocked a BTC Markets request. Both
incomplete journals failed offline review as expected. The public
metadata check later succeeded. A separate 3,600-second retry started
from the same frozen #61 code in a fresh directory. Keep shadow
observations isolated. No sample from the previous attempt counts.

## Provider risk review after PR #64

**Keep M3 open.** The separate #61 retry stopped after the first
minute checkpoint. The market journal recorded 31 observations at
that checkpoint. The shadow journal stopped at 42 observations.
The workspace denied access to BTC Markets and no final market
report or normal worker exit was recorded. Both readers rejected
the incomplete evidence. Neither attempt establishes a venue outage.

| Separate observation | #46 Linux hour | #61 Linux paired | #63 Windows |
|---|---:|---:|---:|
| Scheduled observations collected | 1,800 | 900 | 900 |
| Kraken fresh AUD quotes | 1,514 | 791 | 736 |
| Backup quotes selected | 286 | 104 | 161 |
| Neither quote fresh | 0 | 5 | 3 |
| Recent aligned trades | 1,754 | 898 | 900 |
| Observations missing a qualified backup for either symbol | 4 | 2 | 0 |
| Successful outage exercises | 23/24 | 12/12 | 12/12 |

- **Reliance on the backup.** Kraken alone fell below 95% in
  each interval. Independent Reserve was essential to the combined
  quote result. In the Windows check, 897 usable quotes gave 41
  observations of headroom above the minimum of 856. Losing 42
  would put coverage at exactly 95%, which fails. The five Linux
  and three Windows simultaneous misses all had an aligned trade.
  A trade cannot substitute for a missing quote.
- **ETH exposure.** The first #46 exercise failed despite normal
  primary recovery. Two ETH observations again had no eligible
  backup on #61. All 54 fallback decisions on #61 and all 54 on
  #63 relied on OKX. The [Gate comparison](M3_REFERENCE_OBSERVATION.md)
  observed only one additional ETH match. It cannot establish
  sustained protection or justify promotion.
- **Trade disagreements.** The earlier vetoes remain relevant. No
  disagreement occurred on either recent 30-minute check. Neither
  reproduced the open trade gap at the end of #46. Keep stale,
  uncorroborated and conflicting prices excluded.

### Next engineering check

Use the [portable developer hour](M3_DEVELOPER_HOUR.md) to check the
BTC Markets and CoinJar routes, run the existing collector and verify
the private files automatically. The underlying collector command is
documented below for diagnostics. Do not start both.

Use the locked backend in a clean development environment that permits
all public providers. Preserve the frozen application and 250 ms
depth target. From the backend directory run the following once.

```sh
AUTOTRADER_DEPTH_SAMPLE_MS=250 python -E -s -m scripts.market_data_soak --seconds 3600 --warmup-seconds 60 --journal --shadow-journal
```

Keep the worker exit, final JSON and both journals together privately.
Check the journal against the report and independently review all
24 outage exercises, quote gaps, fault injections and both archives.
Require all 1,800 observations for uninterrupted evidence and apply
the existing operational checks. Record disagreements, weak intervals,
trailing gaps and reliance on each backup even on an aggregate pass.
Do not remove a blocked provider or extend freshness limits. This
remains an engineering task. No repeat Windows owner check is needed.

### Developer hour checkpoint after PR #66

The scheduled portable attempt ended before collection started. In a
separate Linux development workspace, both standard BTC Markets routes
passed preflight. Authenticated Git cloning was unavailable. The local
source tree matched GitHub tree `32c0118c82baee84be5e79757faf9e44fc1c1f6c`
on [main after #66](https://github.com/ChrisTheITstudent/AutoTrader/commit/46eaf2b6a11ba428054d6e87563e663fa1186881).
Engineering verified all 141 backend files in a fresh export, checked
the applicable locked versions and started one diagnostic hour using
the documented collector. The portable checkout check was not performed.
No completion credit at this checkpoint. Require the worker exit, both
complete journals, report, source recheck and all unchanged gates.

Offline comparison of existing records found four ETH observations
without a qualified backup on #46, all in the first five minutes.
The first ETH drill also recorded four unavailable decisions.
OKX supplied 50 ETH fallback decisions. Its AUD trade events were
absent from both measured archives, which would trigger the current
archive checks. On the separate #61 paired interval, two ETH
observations lacked a backup and OKX supplied 27 ETH fallback decisions.
That interval passed its drills. Neither interval can fill a gap in the
new attempt. The [exposure summary](M3_DEVELOPER_HOUR.md#interpreting-the-exposure-summary)
keeps these measures distinct.

### Interrupted diagnostic on PR #66

The workspace stopped the process when its network policy blocked the
CoinJar trade route. This establishes an environment interruption.
It does not establish a CoinJar outage. All 141 exported backend files
still matched the original manifest. Both full reviewers rejected the
incomplete journals. The market report was empty and the worker exit
was absent. There is no hour, archive or outage-test verdict.

| Separate attempt | Last checkpoint | Market observations | Usable quotes | Aligned trades | Shadow rows observed |
|---|---:|---:|---:|---:|---:|
| #61 first | 39 min | 1,171 | 1,165 | 1,166 | 1,185 |
| #61 retry | 1 min | 31 | 31 | 31 | 42 |
| #66 diagnostic | 6 min | 181 | 177 | 179 | 206 |

The offline interruption check reconciled these checkpoints with their
own shadow journals. Each had zero missed slots through its checkpoint.
The additional shadow rows do not extend the verified market counts.

During the first six minutes on #66, Kraken had 174 fresh quotes.
Independent Reserve covered three of the other seven observations.
On the remaining four, Kraken quotes had expired and Independent Reserve
was retrying after an invalid spread. Both gaps ended within the sample.
All four had aligned trades, which could not replace missing quotes.
The two trade alignment misses lacked BTC price timestamps. No provider
disagreement was recorded through this checkpoint.

At the #66 checkpoint, M3 remained open pending a full hour on a host
with sustained provider access. The [initial checks](M3_DEVELOPER_HOUR.md)
can detect a problem at startup but cannot guarantee later access.
Windows #63 remained accepted. The #68 run began from zero.

## Windows developer hour on PR #68

**Passed for this interval.** The owner supplied a completed aggregate
report for [main after #68](https://github.com/ChrisTheITstudent/AutoTrader/commit/00f22b079aaf80feaa132c6dd96468a8271919e1).
The [comparison with #61](https://github.com/ChrisTheITstudent/AutoTrader/compare/c9ebaf17d37456ec30329c4a9495ad68ea85700d...00f22b079aaf80feaa132c6dd96468a8271919e1)
shows changes to reporting, checks and launch scripts, tests and
documentation. The application, market collector and dependencies were
unchanged. This was a public-data exercise, separate from the Windows
#63 paired paper and market check.

The #68 runner reported completion, both exit fields zero, no failures,
no callback errors and no review flags. Its local review checks timing,
journals, archive reports, simulated outages and injected faults. The
[offline #69 checker](https://github.com/ChrisTheITstudent/AutoTrader/blob/afd314e16d28e2b462f03e37bd253cc1b6c1325b/backend/scripts/review_hour_summary.py)
returned `consistent_claim` for the original #68 revision. Engineering
checked the shared totals, without access to the private Windows files.
The summary cannot independently establish their origin or integrity.

| One uninterrupted hour | Result |
|---|---:|
| Scheduled observations collected | 1,800 / 1,800 |
| Simulated primary outages passed | 24 / 24 |
| Usable AUD quotes | 1,796 (99.78%) |
| Kraken fresh and selected | 1,753 (97.39%) |
| Independent Reserve selected | 43 |
| Aligned AUD trades | 1,800 (100%) |
| Disagreements / fresh quote vetoes | 0 / 0 |
| BTCUSDT / ETHUSDT archive events | 96,321 / 69,268 |
| Required AUD venues missing from either archive | 0 |
| Isolated fault checks | Passed |

### Quote availability and recovery

Both AUD quote feeds were fresh on 1,568 observations, only Kraken on
185, only Independent Reserve on 43 and neither on four. Of Kraken's
47 misses, the backup covered 43. The combined count exceeded the
minimum of 1,711 by 85. At exactly 1,710 the strict quote gate would
fail. The separate trade minimum is 1,710.

The first, second and fifth five-minute periods had 149, 148 and 149
usable quotes out of 150. Each other period had 150. Every period
had 150 aligned trades. Four observations lacked a fresh quote despite
an aligned trade. The longest such gap was three consecutive samples.
No quote or trade gap remained open. The summary does not identify the
cause of the misses. Trades received no quote credit.

### Dependence on one backup

The table covers BTC and ETH price references. These are separate from
the AUD quote feeds above. Each row covers the same 1,800 checks.

| Reference | Both eligible | Only OKX | Only Kraken | Neither | Fallback selections during drills |
|---|---:|---:|---:|---:|---|
| BTCUSDT | 1,156 | 644 (35.78%) | 0 | 0 | 53 OKX |
| ETHUSDT | 744 | 1,056 (58.67%) | 0 | 0 | 53 OKX |

Every simulated outage succeeded, with zero unavailable fallback
observations. OKX supplied all 106 fallback selections. Normal eligibility
and actual drill choices measure different things. A simultaneous loss
of the primary and OKX remains a risk, especially for ETH.

[The earlier comparison](#provider-risk-review-after-pr-64) recorded four
uncovered observations on #46, two on #61 and none on #63. The #46
hour failed one ETH exercise and ended with a trade gap. Neither condition
recurred on #68. Joint AUD quote misses did recur, as on #61 and #63.
This hour did not reproduce previous price conflicts or establish
continuous coverage in quiet or volatile markets. Preserve all failed
and interrupted runs separately.

### Simultaneous loss of the primary and OKX

A separate offline exercise used the unchanged reference policy with
a 15-second primary age limit and a 100 basis point disagreement limit.
For each symbol, start with prices of 100, remove Binance and OKX and
vary the remaining Kraken input. These are constructed cases, independent
of the 24 Windows exercises.

| Kraken condition at loss | Result for each symbol |
|---|---|
| Missing, or fresh without prior agreement | No selection |
| Last receipt aged 15,001 ms, or prior agreement aged 120,001 ms | No selection |
| Fresh after an earlier price of 102 against 100 revoked agreement | No selection |
| Fresh with a valid agreement | Kraken fallback |

All ten unsupported cases withheld the price. Both eligible cases used
Kraken. With only the primary returning, selection stayed off at return
and 4,999 ms later, then resumed at 5,000 ms in all 12 trials.
This verifies the selector response. Network uptime remains uncertain.

### Limits for the next milestone

- Keep missing or disputed inputs ineligible. Record single-provider
  dependence alongside unavailable samples in future reviews. Engineering
  should test coincident losses and recovery before relying on redundancy.
- The #63 process memory peaks and the #61 resource measurements describe
  those workloads only. The two Windows worker peaks sum to 217,133,056
  bytes, about 2.55% of the reported physical memory. Peaks can occur at
  different times and exclude other workloads. Actual free memory remains
  unknown. No memory budget was inferred.
- Keep the [liquidity comparison](M3_SHADOW.md) observational. Changing
  qualification still requires separate evidence and approval.
- Retain the [M0 gates](../requirements/M0.md). No evidence here
  establishes strategy returns, unattended trading readiness or
  complete tick history. No deployment, new spending or real orders.
