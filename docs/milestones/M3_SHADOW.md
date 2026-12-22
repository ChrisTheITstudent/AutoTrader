# M3 AUD liquidity study - 22 December 2026

**Decision - retain active qualification.** Owner authority covers observation
only. No market qualification, risk, strategy, learning or order changes.
Starting equity remains AUD 50 simulated. No credentials or new subscriptions.

## Boundaries and reproducibility

The optional soak recorder writes existing public AUD status snapshots to a
separate local journal. A second process reads it and outputs aggregate counts
and a cost diagnostic. No calls back into the application, price publication,
broker connections or order submission. The producer does incur extra disk
writes and may fail if storage is exhausted. Leave the switch off for normal
owner verification. Keep journals private and outside Git. Remove the switch
and stop the reader to discontinue observation.

From backend with the project environment and existing dependencies, run in
PowerShell. In another terminal use the printed shadow path for the reader.
Omit --follow for offline comparison. Use one archive per FX window because
BTC and ETH captures can carry the same AUD events.

```powershell
$env:AUTOTRADER_DEPTH_SAMPLE_MS = '250'
python -m scripts.market_data_soak --seconds 1800 --warmup-seconds 60 --journal --shadow-journal
python -m scripts.liquidity_shadow --follow "SHADOW_JOURNAL_PATH"
python -m scripts.liquidity_replay "ARCHIVE_PATH"
python -m pytest tests/test_liquidity_shadow.py
```

Reader exit zero indicates a final record with reconciled poll and trade
totals. Inspect scheduled versus observed counts and the separate producer
verdict. A partial journal exits nonzero. Local counts do not authenticate
the producer. For formal acceptance independently review the standard journal
and owner evidence. Never combine shadow counts with the trade numerator.

## Evidence rules

- Compare the unchanged aligned trade baseline with a separate USDT/AUD
  screen. Distinguish trade alignment failures, midpoint fallbacks, disagreement
  and unavailable snapshots. One primary bid/offer from Kraken and one from
  Independent Reserve are required. These are separate venue feeds. Shared
  counterparties, common upstream failures and executable fills remain unknown.
- Require observing status, valid venue identities, fresh event and receipt
  within 15 seconds, no future timestamps, no timestamp regression or changed
  price/size under a repeated event timestamp. Require BTC and ETH alignment
  on the public run. Reject inter-book time skew above five seconds.
- Check every reported fresh trade against 300-second event and 65-second
  receipt limits. Preserve every upstream disagreement veto, including the
  previously observed OKX trade 93640. No majority override. Require the
  entire range across fresh trades and book extremes to stay within 100 bp
  of the low. Require positive overlapping spreads with individual and
  combined width at most 25 bp and at least AUD 25 displayed on each side
  at each venue. This tests the existing 50% exposure ceiling at initial
  equity. Top-of-book size cannot establish deeper liquidity, queue position,
  minimum order eligibility or realised execution.
- Require three consecutive valid observations and an event advance at each
  venue since the streak began. Invalid samples, skipped slots and intervals
  above three seconds break the streak. Reason counts record the first veto.
- Score persistence retrospectively at the next sample. Require continued
  support, both event times advancing, and neither bid lower nor ask higher
  on either venue. Missing updates are unconfirmed. This never alters a prior
  decision. Two-second sampling cannot establish continuous availability.
- FX cost in basis points is 10000 times one minus the ratio of lowest bid
  after a 10 bp illustrative fee to highest ask plus a 10 bp fee. Report the
  maximum across instantaneous passes before stabilisation. This isolates FX
  friction and excludes asset legs, market impact and latency. It is neither
  a fee schedule nor a strategy return.

## Comparative archive replay

Archive validation precedes replay. Only events available by each two-second
tick enter a new in-memory reference. Replay assumes healthy discovery and
connections for recorded venues. Repeated receipts may be absent. The baseline
is reconstructed FX only, without BTC/ETH alignment or full network history.

| Archive SHA-256 prefix | Ticks | Trade | Midpoint | Unavailable | Supported with trade | Additional |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 15ff37da1d389f0e | 75 | 65 | 7 | 3 | 13 | 0 |
| 607cc4cc4a4a9187 | 79 | 65 | 10 | 4 | 2 | 0 |

An exploratory version counting repeated snapshots produced four apparent
additions. Requiring both feeds to advance removed all four. At the next
tick ten of the 15 supported observations lacked dual refresh, four lost
support and one worsened. None confirmed persistent two-sided prices. These
short development windows were used to refine the checks and cannot be
treated as independent validation.

## Fault and duration evidence

The accelerated 24-hour fixture covers 43,200 two-second observations.
Across 720 cycles, conflicts, primary outages, insufficient size, stale books
and backup outages broke support. No injected failure or first two recovery
polls counted. All 38,160 expected later observations were supported, while
the simulated baseline stayed at zero. Additional tests exercise disjoint
and crossed books, invalid quantities, delayed arrivals, future data,
journal interruption, inconsistent counters, corrupt archives and costs.
This fixture tests logic. It cannot measure real network uptime.

## Linux public run - 1,800 seconds

All 900 scheduled polls recorded. Final reader output matched offline replay
byte for byte (private input SHA-256 prefix 643b64043285bb1a). The standard
journal reconciled with its report. Market operational checks, drills and
archive quality passed. The owner assessor flagged host only. This Linux
market run did not include a concurrent paper ledger or Windows verification.
The reader was refined during capture and replayed earlier rows before
following the tail. This was a development sample.

- 899 aligned Kraken trades. One last trade lacked aligned symbol data.
  No all-stale interval or disagreement exercised a real recovery.
- Kraken quote fresh 845/900, Independent Reserve 897/900. The existing
  selector used 55 backup quotes for 900/900 usable quotes.
- 100 supported with trade and zero additional. First rejection counts
  were 438 awaiting stability, 258 excessive time skew, 46 thin and 58
  missing a book. Of 100 next polls, 70 lacked dual refresh, 28 lost support,
  one worsened and one retained both sides with fresh updates. The maximum
  screened FX round-trip estimate was 43.8870 bp.
- This cannot resolve the prior Windows 848/899 trade result. Retain the
  original failure and veto policy. Before considering any active proposal,
  collect longer uninterrupted holdout runs across quiet and volatile
  markets including Windows, capture stale and disputed intervals with
  native venue evidence, test disconnects and restarts, compare subsequent
  executable size and adverse price movement, and document false positives
  and operational overhead. Obtain owner approval before any active change.

## Reproducible fault audit - 23 December 2026

From backend, run `python -m scripts.liquidity_faults SHADOW_JOURNAL_PATH`
on a complete journal with all slots present. At every supported poll the
audit forks the preceding comparison state separately for each intervention.
It checks the rejection reason, streak reset and next two available polls.
A positive result requires at least one complete recovery window and zero
violations. Missing follow-ups are reported separately. This tests suppression
during recovery. It cannot certify network recovery or market acceptance.
The untouched path reports missed-trade outcomes and subsequent persistence
for gap candidates only. No synthetic fault enters the original data.

On the prior 900-poll capture all 500 interventions were rejected. There
were 995 subsequent checks, five unavailable at the end and zero violations.
Of 100 size changes, 70 triggered revision protection first and 30 reached
the thin-size veto. This is repeated testing of one sample.

### Separate partial Linux observation

A planned 3,600-second public run was interrupted by loss of the execution
environment. At the last verified read 904 polls contained 871 aligned trades
and 33 midpoint fallbacks. Two consecutive fallback polls (slots 82 and 83)
had shadow support. All five venues' recorded trades exceeded 300 seconds.
The next samples respectively lacked a dual refresh and lost support.
These are adjacent observations, not independent recoveries. No final market
verdict, Windows pass or evidence for changing qualification follows.

The separate concurrent 1,800-second synthetic ledger finished before the
disconnect. It paused after 61 decisions, rolled back at 121 and reconciled
180 fills to zero inventory and AUD 46.14029420 from AUD 50, including
AUD 3.23875895400 in fees. Peak worker memory was 60,989,440 bytes.
Accounting validation returned no failures. This is a fixed cost exercise.
