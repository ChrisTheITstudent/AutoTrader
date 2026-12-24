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
