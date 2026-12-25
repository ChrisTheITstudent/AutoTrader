# Comparing public BTC and ETH trades

## Question and scope

The failed ETHUSDT exercise on #46 had no fresh fallback. Would a
different venue supply recent observations during a quiet interval on
OKX? Compare Binance, OKX and Gate trades in one isolated process.
This study cannot reconstruct the earlier outage. No source registration,
account access, keys, order path, active database or application callback.
It cannot qualify a provider or override the active selector.

## Run and review

Use the locked backend environment. The opt-in command makes public
metadata requests and opens public trade sockets. No paid service is
needed. Keep files under the ignored logs directory. Capture accepts an
even number of seconds from 60 through 1,800. Keep each run separate.
Replace the sample path with the exact path printed at startup.

```powershell
python -m scripts.reference_shadow --seconds 1800
python -m scripts.review_reference_shadow "logs/reference-shadow/soak-REPLACE_WITH_ID.jsonl"
```

Validate spot pairs at startup and start another metadata check around
minute 20 on captures longer than 25 minutes. A failed check, lost socket,
missed interval or contradictory update stops capture without a completion
record. Preserve interrupted files. A new run starts from scratch.
Version 2 rejects a lower ID or event time, checks the last saved sample
for all six feeds, and stamps new Binance and Gate frames on receipt
before decoding. The OKX adapter supplies its own receipt time.
A complete journal does not independently attest a metadata response.
The reader also recognises the pilot format. Files cannot prove their
own provenance.

## What counts

- Use fixed native symbols for BTC and ETH against USDT. Confirm the
  [Gate spot trade channel](https://www.gate.com/docs/developers/apiv4/ws/)
  and both subscribed pairs. Require ordinary spot trades, positive
  amounts and prices, and consistent native event times. Truncate
  sub-millisecond timestamps without rounding them forward. Binance
  and OKX use their existing public aggregate trade formats.
- After a ten-second startup period, save the latest observations every
  two seconds. Repeated trades cannot refresh their receipt. Require a
  complete schedule and consistent timestamps. Counts represent sampled
  time, not the number of transactions. Early absent sources stay in
  the denominator. All six must appear by the last sampled slot.
- Exclude future timestamps. Require both event and receipt within 15 s
  for Binance. For the other two, event age must be at most 30 s and
  receipt age at most 15 s. Reject a range above 100 basis points (1%
  of the low price) among recent inputs. Require a recent Binance trade
  and at most 15 s between the earliest and latest recent trades.
  Any such conflict prevents a match.
- A Gate-only match means a recent Binance and Gate pair met this screen
  with no recent OKX trade in the same sample. The comparison omits
  Kraken, cached agreements, order books, lot sizes, fees, depth and
  simulated routing. It cannot demonstrate an actual backup recovery,
  independent funding, executable liquidity or profitability.

The original trial stopped on an HTTP read timeout during the metadata
recheck after 605 of 900 scheduled observations. The reader rejected
the incomplete evidence. No conclusions are drawn from that partial file.

## Separate 30-minute comparison on 25 December 2026

The version 2 capture completed all 900 scheduled observations in journal
1798181208752387385. Both the capture and the offline review succeeded.
The capture script matched #59. The stricter timestamp ordering check
in the merged reviewer also passed. The incomplete first trial remains
separate.

| Sampled result | BTCUSDT | ETHUSDT |
|---|---:|---:|
| Binance recent | 900 | 900 |
| OKX recent | 900 | 899 |
| Gate recent | 900 | 861 |
| Both matched | 900 | 860 |
| Only OKX matched | 0 | 39 |
| Only Gate matched | 0 | 1 |

The single Gate-only ETH match lasted one sampled interval. It gives
no evidence of sustained protection in a ten-second outage. There is
no overlap with the historical #46 outage. Keep the study isolated.
No active venue, route or qualification change is proposed.

A disposable SQLite check replayed the 1,800 sampled **OKX** records,
with 689 distinct BTC and 519 distinct ETH trades. For each identity,
the original receipt was retained on replay and an injected price
conflict was rejected. All nine explicit reopen checks matched. This
exercise checks stored identity and receipt handling only. Gate data
never entered the active system.
