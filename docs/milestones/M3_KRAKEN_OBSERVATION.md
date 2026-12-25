# Kraken USDT/AUD quote study

This isolated experiment has no application callback, credentials, order
path or write to the market database. Both channels come from Kraken.
They share one socket and one venue. Neither channel independently
corroborates the other. Results convey no execution or valuation authority.

## Reproduce

Use the locked development environment from backend. Run one public
capture at a time and retain the private journal path printed on startup.
The script creates an exclusive file under ignored logs/kraken-shadow.
It stops on a transport error or size limit. Do not resume partial files.
Use the exact path from that invocation in the second command.

```powershell
python -m scripts.kraken_capture --seconds 1800
python -m scripts.review_kraken "logs/kraken-shadow/soak-REPLACE_WITH_ID.jsonl"
```

Capture permits 60 to 3,600 seconds, bounds WebSocket frames at 64 KiB
and caps the journal at 64 MiB. The review requires the final record,
matching frame count, increasing or equal clocks, bounded timing drift,
both subscription confirmations, correct instrument and ordered snapshots.
Status connection identifiers are omitted. File checks detect structural
errors and cannot authenticate the origin of a journal.

## Interpretation

- Replay the [BBO ticker](https://docs.kraken.com/exchange/api-reference/spot-websocket-v2/ticker)
  and [depth 10 book](https://docs.kraken.com/exchange/api-reference/spot-websocket-v2/book)
  from the same connection. Sample every two seconds after subscription
  requests. An arriving frame must precede the sample on both clocks.
  The comparison counts observations before production storage sampling,
  trade checks, other venues and reconnects. It cannot predict production
  availability. The active 30-second progress watchdog remains unchanged.
- Apply edits in wire order, remove zero quantities, truncate each side
  after a complete frame and verify the [Kraken checksum](https://docs.kraken.com/exchange/guides/websockets/book-checksum-v2)
  with decimal precision. Crossed or corrupt books abort review. A valid
  wide spread suppresses the quote. A snapshot without an event time can
  seed depth only. Deeper changes and heartbeats cannot refresh the top.
  Changes to the best displayed quantity count as changes to that level.
- Require the event and receipt to be visible and no older than 15 seconds.
  Keep the existing 25 basis point spread limit. Compare bid and ask prices
  exactly. The outcome says nothing about fill sizes, queue position or
  whether displayed liquidity remains available.
- The first-arrival series retains the first eligible ticker message for
  an exchange millisecond. The experimental series uses the last message
  received by that sample within the same millisecond. It expires when
  the first series does. A later arrival cannot revise an earlier sample
  or extend the original receipt window. A conflict group counts once per
  millisecond with different prices, even when it spans multiple polls.
  A later message can make agreement worse. Never assume last arrival
  establishes exchange sequence or change production deduplication on
  that basis.

## Discovery capture, 24 December 2026

Journal 1798071125385586744, Linux, 1,200 seconds. Both streams were
observed in parallel. Replay processed 642 ticker frames and 3,877
checksum-verified book frames over 600 two-second samples. The first
series agreed on 497 samples and differed on 10. Eight exchange
millisecond groups contained multiple ticker prices. The last-arrival
series agreed on 507 samples. Neither feed was fresh on the other
93 samples. There were no book-only or ticker-only samples.

The alternative was developed after examining these frames. Treat the
result as exploratory. Test the same reader on a separate capture before
drawing any conclusions. Keep any production proposal subject to owner
review, including ordered history, auditability, independent checks,
faults and the treatment of ambiguous updates. No active provider change.

## Separate 30-minute capture, 24 December 2026

The capture, parser and review script contents were fixed before this
run and checked again afterwards. Journal 1798072372780596708 contained
1,048 ticker frames and 6,012 checksum-verified book frames. There were
35 same-millisecond price conflict groups and no wide ticker frames.

| Two-second samples | First arrival | Last arrival by sample |
|---|---:|---:|
| Both fresh, same prices | 798 | 832 |
| Both fresh, different prices | 34 | 0 |
| Only ticker fresh | 0 | 0 |
| Only book fresh | 0 | 0 |
| Neither fresh | 68 | 68 |
| Total | 900 | 900 |

This comparison supports an accuracy investigation. The book provided
no additional fresh samples in either capture. The samples are correlated
over time and both sources share a venue. The observed price matches
cannot establish the exchange's authoritative sequencing or independently
verify execution quality.

Keep the active feed unchanged. Before proposing a production change,
test delayed and reordered corrections, reconnect boundaries, size
conflicts and adverse spreads across more market conditions. A future
design must preserve both the earlier observed price and the time a
correction actually became available. The current durable quote key
includes exchange milliseconds. Overwriting a row would falsify historical
replay. Never advance timestamps, substitute heartbeats or treat these
two channels as independent liquidity.

After the fixed-reader run, review was tightened to reject monotonic
frame gaps over 12 seconds even if the wall clock drifts. Both original
journals reproduced the same counts under that additional check.

## Locate stale intervals and estimate sampling effects offline

Run these commands from the backend environment. The first takes a
completed per-poll AUD shadow journal. The second expects a different file
containing simultaneous ticker and order book frames from kraken_capture.

```powershell
python -m scripts.review_quote_gaps logs/shadow/soak-EXAMPLE.jsonl
python -m scripts.review_kraken logs/kraken-shadow/soak-EXAMPLE.jsonl
```

The [Kraken ticker](https://docs.kraken.com/exchange/api-reference/spot-websocket-v2/ticker)
subscription uses the best bid and offer change trigger.
[Heartbeats](https://docs.kraken.com/exchange/api-reference/spot-websocket-v2/heartbeat)
tell us about the connection. They never refresh the quote. The gap
review classifies consecutive missing or stale Kraken quotes, checks
exchange and receipt expiry at the time of reading, and compares frame
counters only across adjacent observations. A missing slot breaks a
sequence. A fresh quote can still be vetoed. Price selection is unchanged.

Eight completed journals parsed. The interrupted one failed review.
Journal 1798072642740773442 had 14 primary gaps. Ten recovered on the
same subscription, three involved a retry, and one reached the final
sample. All 64 stale polls saw heartbeat progress without a new published
or sampled-out frame. Sixty exceeded both age checks and four exceeded
only exchange age. The evidence cannot prove why no new quote arrived.
For older journals without frame counters, no retry observed does not
establish a continuous subscription.

### Two-second receipt filter

The replay compares the first eligible message per exchange millisecond
against the same stream with the existing two-second receipt filter.
Both comparisons keep the original exchange time, local receipt time,
freshness and spread checks. Replay withholds future-dated observations.
The filter is isolated from database delays, retries and provider
disagreements, so this measures a sampling effect, not production uptime.

| Journal | Polls | Fresh in both | Neither fresh | Fresh only without spacing | Suppressed frames | Same-ms size conflicts |
|---|---:|---:|---:|---:|---:|---:|
| 1798071125385586744 | 600 | 506 | 93 | 1 | 429 | 19 |
| 1798072372780596708 | 900 | 829 | 68 | 3 | 635 | 88 |

No spaced-only polls occurred in these two captures. Four additional
observations matched both best prices and displayed sizes on Kraken's
checksum-validated book at the time. The channels share one venue. In
these captures, ignoring spacing gained only 4 of 1,500 observations.
Neither approach supplied fresh data at 161 polls. The count of skipped
frames by itself would substantially overstate the possible benefit.

Keep active sampling, same-time handling, independent checks and all
thresholds unchanged. Do not credit a late correction to an earlier
sample or use this analysis for orders or earnings projections.

## Concurrent connection comparison, 24 December 2026

The 1,200-second capture 1798077987407100838 used a separate public
connection alongside the #40 Linux soak. The reader was fixed before
examining this capture. Of 600 two-second observations, 565 had matching
fresh ticker and book prices. Neither had a fresh price at 35. The
capture contained 644 ticker frames, 5,359 validated book frames and
1,198 heartbeats. Two timestamp groups had price conflicts and 13 had
size conflicts. Of 438 ticker frames suppressed by the receipt filter
in replay, keeping all unique events yielded just one additional fresh
observation with matching best prices and sizes.

### Compare at the actual collector times

The following exploratory analysis was developed after the new capture.
Use two complete, simultaneous files from the same host. The first is
the soak's AUD shadow journal and the second is the separate Kraken
capture. File times alone cannot establish common provenance. Never
join observations from different hosts or intervals.

```powershell
python -m scripts.review_kraken_overlap logs/shadow/soak-PRIMARY.jsonl logs/kraken-shadow/soak-PAIR.jsonl
```

The active count means Kraken reported a fresh primary quote. The probe
requires matching prices and sizes from its own ticker and validated
book, without a conflicting same-time ticker update. Both remain a
single venue. Counts compare availability, not equality of prices across
sockets, independent liquidity, or eligibility to trade.

The comparison samples immediately before the collector's recorded
observation time, after the status read. The guard excludes the final
part of the frame history to test sensitivity to timing. Both recording
and elapsed clocks must precede the cutoff. Exchange event times must
be no later than the cutoff. Expiry always uses the full observation time.
A primary reported fresh that expired by the read time is separate from
both fresh and missed counts. Observations at or beyond the earlier of
the recorded and planned capture end are excluded. The guard can exclude observations at the start of
the shared interval. No interpolation or unobserved slots.

| Excluded recent history | Observations | Both | Active only | Probe only | Neither |
|---|---:|---:|---:|---:|---:|
| 0 ms | 600 | 554 | 3 | 8 | 35 |
| 250 ms | 600 | 550 | 7 | 8 | 35 |
| 1,000 ms | 599 | 546 | 10 | 8 | 35 |

Across all three comparisons the same eight probe-only observations
appeared. At zero-based slots 317-322 the active collector was waiting
to retry twice and connecting four times after no price progress. It
returned at slot 323. At 352 and 548 it was receiving with a stale
published quote and a recent sampled-out frame. Independent Reserve
covered all eight. There was no disagreement veto at these times.

This is one reconnect episode. It cannot establish what a different
retry policy would have delivered, or that the sampled-out frames would
have been safe to publish. No watchdog, freshness, eligibility or
connection policy changes. Repeat on a separate interval and investigate
active-only observations before considering any architecture proposal.

## When only the active Kraken connection is fresh

On 25 December 2026 we reviewed the same #40 interval above with
additional diagnostics. Repeating the overlap command produced the same
headline counts. The new breakdown explains why the second connection
could not supply a matching pair at an observation. It does not establish
which price was correct.

| Recent probe history excluded | Active only | Ambiguous same millisecond | Missing or expired ticker or book | Different prices or sizes | Active outside probe cutoff |
|---|---:|---:|---:|---:|---:|
| 0 ms | 3 | 3 | 0 | 0 | 0 |
| 250 ms | 7 | 5 | 1 | 1 | 1 |
| 1,000 ms | 10 | 4 | 5 | 1 | 6 |

With no history excluded, observations 205 and 206 had conflicting
sizes on the probe within an exchange millisecond. Observation 468
had both price and size conflicts. No veto at these observations.
Consecutive observations can refer to the same group of frames.

Each active-only observation has one reason. Missing, expired or late
evidence takes precedence over conflicts, which take precedence over a
simple price or size difference. An absent book quote can also mean the
book lacks an eligible top level. The last column overlaps the others.
It counts active receipts at or after the probe cutoff or active events
later than that cutoff. Only the probe history is shortened. That makes
the larger exclusions a timing sensitivity check, not a fair comparison
of connection speed. No inference about the publication time of a quote
can be made from the receipt time alone.

The reader separately counts primary observations dated ahead of the
read and those that expired by the read. These have no availability
credit on either side of the comparison. It preserves the original market
verdict. Neither a heartbeat nor an ambiguous update refreshes a probe
quote. No new provider, active filter or price selection is authorised.

## Exposure to losing one quote venue

From backend, select one completed AUD shadow journal with every
scheduled slot present. Run each interval separately.

```powershell
python -m scripts.review_quote_exposure logs/shadow/soak-EXAMPLE.jsonl
```

This offline stress test removes usable samples that depended entirely
on one venue during a hypothetical outage. It never adds a quote, fills
a gap, reverses a disagreement or changes the original verdict. It
keeps the original reported freshness flags. Samples where both books
were fresh are left unchanged. That is an optimistic assumption. The
test cannot show whether a remaining book would still qualify, provide
sufficient size, or support an execution in a real outage.

The minimum is the first whole count strictly above 95% of all samples.
The margin in polls is the observed usable count minus that minimum.
For each source the report locates the earliest worst window of 15, 30,
150 and 450 slots where the capture is long enough. At the scheduled
two-second cadence these represent 30 seconds, one, five and fifteen
minutes. They are slot counts, not measured outage durations.
The shortest breach includes all slots from the first to the last
necessary loss, including any unaffected samples in between. Null means
the original quote gate already failed or even removing every unique
sample from that venue would leave enough quotes in this simplified test.

### Historical review on 25 December 2026

Nine complete files were readable. One interrupted file was refused.
Only the five intervals of at least 30 minutes are shown. Each row
uses its own original denominator. IR means Independent Reserve.

| Shadow journal | Usable / polls | Minimum | Kraken only | IR only | Most IR-only in 150 slots | Shortest IR loss window to miss the minimum |
|---|---:|---:|---:|---:|---:|---|
| 1797942705538780366 | 900 / 900 | 856 | 3 | 55 | 31 | 293 slots |
| 1798006107329654103 | 1,669 / 1,800 | 1,711 | 31 | 85 | 28 | Already below |
| 1798012696115000935 | 1,793 / 1,800 | 1,711 | 24 | 80 | 25 | None |
| 1798072642740773442 | 896 / 900 | 856 | 4 | 85 | 53 | 85 slots |
| 1798077693588848833 | 900 / 900 | 856 | 22 | 73 | 28 | 432 slots |

In journal 1798072642740773442 the 85-slot interval starting at slot 142
contained 41 IR-only observations. Removing just these would leave
855/900, exactly 95%, which fails. The worst 150-slot loss would leave
843/900. Those are simulated losses. The observed result remains 896/900.
The prior failed hour remains failed. Continue investigating independent
backup interruptions and inactivity on Kraken. No provider or threshold
change follows from this test.

## One-hour comparison on 25 December 2026

The [Linux hour](M3_ACCEPTANCE.md#one-uninterrupted-hour-on-pr-46)
used an unchanged #46 collector and a separate public Kraken probe.
The active service had 46 sequences without a fresh Kraken quote,
longest 25 observations. Of 286 misses there were 209 stale, 60 in
retry, ten awaiting an update and seven without a sample. Independent
Reserve covered all 286. Of 209 stale checks, 208 recorded heartbeat
progress without a new published or sampled-out frame. One lacked
a preceding observation. Twelve retries followed no price progress.

The separate 3,600-second probe recorded 1,688 ticker frames, 8,326
validated book frames and 3,594 heartbeats. At its own 1,800 samples,
1,543 matched on price, 25 differed, one had a fresh book alone and
231 had neither. Across 64 same-millisecond price conflict groups and
114 size conflict groups, the last-arrival price comparison matched at
1,568 observations. This cannot determine authoritative event order.
Removing receipt spacing in the isolated replay recovered 13 fresh
samples with matching prices and sizes. It left 232 with neither
spaced nor unspaced ticker fresh.

### At actual collector times

Only 1,791 active observations fell inside both recordings. The replay
uses the earlier cutoff rules and never substitutes one feed for another.

| Recent probe history excluded | Both | Active only | Probe only | Neither |
|---|---:|---:|---:|---:|
| 0 ms | 1,459 | 46 | 53 | 233 |
| 250 ms | 1,458 | 47 | 52 | 234 |
| 1,000 ms | 1,434 | 71 | 48 | 238 |

At zero exclusion all 46 active-only observations coincided with
ambiguity on the probe. Seventeen involved size only and 29 both
price and size. At 39 of 53 probe-only observations the active feed was
retrying and at 14 it was stale. Independent Reserve already covered
all 53. Forty-eight probe-only slots appeared under all three cutoffs.
Even counting every sample with either connection fresh would leave
233/1,791 without coverage under the unguarded comparison. A second
socket alone cannot meet the standalone target on this interval.

The exposure test found 1,499 usable observations with both books
fresh, 15 with only Kraken and 286 with only Independent Reserve. In the
worst 150-slot interval, losing Independent Reserve would remove 66.
Withholding it from slot 480 through 854 inclusive would remove 90,
leaving 1,710/1,800 and failing the strict quote gate. These are
hypothetical removals. The actual quote gate passed. The independent
ETHUSDT drill failure still prevents operational acceptance.

## Testing one possible write every two seconds

An incoming update can arrive just after a quote was saved and then
expire without ever reaching storage. An isolated replay asks what would
happen if a clock saved the newest valid update at each two-second
boundary. It never writes market data or changes the running feed.

From backend, supply complete journals from overlapping collectors on
the same host. Keep them private. The code rejects missed slots and
non-overlap. A valid file cannot prove its own origin.

```powershell
python -m scripts.review_kraken_spacing SHADOW_PATH KRAKEN_CAPTURE_PATH
```

- Both estimates use the probe connection. Read them at the actual
  collector timestamps. The first estimate takes the first advancing
  event allowed by the existing two-second receipt filter. The second
  tests all four preselected offsets against the probe start. It has one
  write opportunity every two seconds. Unused opportunities expire.
- Require prior receipt on both clocks, no future event and both existing
  15-second age checks at use. No age credit from waiting or writing.
  A read wins a tie with a write. A write wins a tie with an incoming
  frame. An unchanged event is never rewritten.
- Apply identical conservative exclusions to both estimates. Clear
  earlier evidence across a wide ticker or conflicting prices or sizes
  within one millisecond. Count separately how often the first estimate
  met the age checks before exclusions. For a match, require the latest
  unambiguous ticker and checked book to agree with the stored estimate
  on both prices and quantities. This is a same-venue check.
- Gains and losses are paired changes on the same observations. Flag
  any changes during actual unusable slots separately. Withhold any
  gain under an active disagreement. An ideal clock and instantaneous
  storage ignore retries, scheduling delays and transaction failures.

### Historical phase comparison

The earlier 1,200-second probe overlapping journal 1798077693588848833
had 600 comparable reads. Of 563 first-arrival quotes within age, 28
were excluded after conflicting events. The conservative first estimate
was fresh at 535 and matched at 193. Fixed clocks were fresh at 540 to
560 and matched at 362 to 525. The largest count came at 500 ms.

The one-hour #46 comparison had 1,791 overlapping reads. There were
1,544 first-arrival quotes within age, 247 expired and 175 excluded
from the age-fresh set following conflicts. The latter comprised 86
at the disputed time and 89 older quotes. That left 1,369 fresh
observations, with 551 matches.

| Offset (ms) | Writes | Fresh | Fresh gained / lost | Matched | Matches gained / lost |
|---:|---:|---:|---:|---:|---:|
| 0 | 681 | 1,398 | 93 / 64 | 908 | 590 / 233 |
| 500 | 674 | 1,427 | 103 / 45 | 1,007 | 646 / 190 |
| 1,000 | 678 | 1,456 | 122 / 35 | 1,163 | 734 / 122 |
| 1,500 | 675 | 1,487 | 130 / 12 | 1,338 | 841 / 54 |

The highest count shifted to 1,500 ms. All four clocks lost some
previously matching reads. Neither interval contained an unusable
active quote in the overlap. This cannot show recovery of any actual
gap. The app does not apply this replay's additional conflict filter.
Keep the running sampler unchanged.

## When both AUD quotes are unavailable

For one completed market shadow journal, run the existing command from
the backend directory. It reads local observations only.

```powershell
python -m scripts.review_quote_gaps "logs/shadow/soak-REPLACE_WITH_ID.jsonl"
```

The `neither_fresh_details` rows count only sampled times when neither
venue reported a fresh quote. Their total must equal the existing
`neither_fresh` count. Keep missed sampling times and fresh quotes
blocked by disagreement separate. Several polls can describe one
interruption. Do not count them as separate incidents.

- `kraken_state` distinguishes an expired price from waiting for a
  new one or retrying the connection.
- `book_state` and `book_error` describe Independent Reserve. A
  `nonadvancing_aud_book` result means the incoming timestamp failed to
  advance past the last accepted or wide book. The report cannot
  distinguish an identical response from an older one or two updates
  within one millisecond. Unrecognised errors are grouped as `other`.
- `retained_book_at_read` describes the previously saved book at the
  recorded read time. It can be absent, expired or within both age limits.
  Even a recent saved price stays unavailable while the service retries.
  An observation here provides no execution or trading permission.

In historical shadow journal 1798072642740773442, four observations had
neither quote. The backup reported a read timeout with an expired saved
book in all four. Kraken was retrying in two and awaiting an update in
two. The separate #46 hour had no simultaneous misses. These are
independent intervals.
