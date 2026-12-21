# M2 archive and offline replay

## Reproduce a market observation window

From the backend directory, use the locked development environment and the same database configuration as the collector. Pick an unused file name on a local filesystem that supports hard links. SQLite defaults to the current directory. A Compose database is accessible from the backend service network only. Keep PostgreSQL private.

```powershell
$archive = "data/BTCUSDT-$([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()).atmarket"
.\.venv\Scripts\python.exe -m scripts.market_archive export $archive --symbol BTCUSDT --minutes 30
.\.venv\Scripts\python.exe -m scripts.market_archive verify $archive
.\.venv\Scripts\python.exe -m scripts.market_archive replay $archive
```

The export reads the eight market tables in one SQLite transaction or PostgreSQL repeatable-read transaction. Use --end-ms with a UTC Unix millisecond timestamp for an explicit exclusive end. Use adjacent half-open windows to avoid overlap. The default end is the current time. Capture after pending writes settle, before retention prunes them. Late writes can change a subsequent export of the same window. Preserve the original segment and its digest to reproduce a run. Snapshot files remain on the owner's disk until manually removed. Keep them outside Git, cloud sync and public shares.

Each segment covers one of BTCUSDT or ETHUSDT and 1-60 minutes of observation times. The limits are 50,000 events and 32 MiB. Excess or empty windows fail. Shorten busy windows and retry. Daily storage requirements depend on actual volume. Existing files cannot be overwritten by the exporter. Write failures do not publish a partial destination. The on-disk JSON lines include a versioned header, event records and a count/SHA-256 trailer. The digest detects accidental changes. A party able to replace the entire file can also replace its digest. There is no signature.

## Replay semantics

Verification and replay need no database, exchange connection or credentials. Every record is validated before the first event is emitted. The CLI emits one JSON object per line to standard output. The Python iterator is app.market_data.archive.replay(raw_bytes, through_ms=...). The optional --through-ms cutoff is inclusive. Consumers must advance their simulation clock to available_ms and handle all observations with the same timestamp together before making a decision.

- Replay order is ascending by available_ms, record kind, venue and numeric identity. Ties are deterministic. This cannot recover sub-millisecond arrival order.
- Available time is the maximum of the recorded exchange and local receipt, ingestion or sampling timestamps for the record. A late REST repair appears when it was received. A candle must have closed and been ingested. The exchange opening time identifies a candle but does not make its closing price available.
- Book quotes have local receipt timestamps only. Depth becomes available after its sample timestamp. Original event times, decimal strings and provider identity remain intact. Local times approximate observability. They do not establish exact database commit times.
- All USDT/AUD observations are shared context. Keep them separate from spot instruments and deduplicate by venue, pair, kind and trade ID or quote event millisecond when combining symbols. Kraken and OKX price references cannot stand in for Binance executions, quotes or volume.
- Counts cover the captured records only. Missing aggregate IDs and missing closed minutes are measured strictly between the first and last observed identities. Zero internal gaps cannot establish completeness at either edge. Cache retention, outage periods and sampling can all remove information.

## Coverage and repair

Archives containing `aud_venue` use v3. Otherwise sampled USDT/AUD quotes select v2 and remaining segments retain v1. Native venue IDs stay as strings. For deterministic tie-breaking compare the integer value of a numeric ID or the full UUID within each source. The first receipt controls replay availability even if later polling sees the same trade. Replaying the sampled cache cannot establish the exact state of a live network connection. Readers validate the version against the actual record types. Quotes include both prices and sizes. The event timestamp identifies a sample. Never count a quote as a trade. These records cannot reconstruct every display decision or outage.

`availability_spans` measures gaps in observation time by source and stream, including leading and trailing milliseconds. A missing stream has no entry. `missing_open_ms` lists every absent full UTC minute entirely inside the observation window, including the edges. Partial minutes and candles from earlier backfills are excluded from the expected set. A candle received after the window is absent even if it is now in the database. Use strict verification to return a nonzero exit code for missing minutes or no evaluable minutes.

From the backend directory, with the migrated local database configured, run the following commands. The first checks the archive, the second checks the cache without a network call and the third explicitly requests public data for missing intervals. Set the same exclusive UTC end in both cache commands to compare the same hour.

```powershell
.\.venv\Scripts\python.exe -m scripts.market_archive verify $archive --require-full-minutes
$end = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
$end -= $end % 60000
.\.venv\Scripts\python.exe -m scripts.repair_minutes --symbol BTCUSDT --minutes 60 --end-ms $end
.\.venv\Scripts\python.exe -m scripts.repair_minutes --symbol BTCUSDT --minutes 60 --end-ms $end --apply
```

Repair accepts 1 to 1,000 closed minutes for BTCUSDT or ETHUSDT. It checks spot availability, requests at most one page spanning the gaps and rejects partial or out-of-order pages before writing. It inserts only missing rows, records current ingestion times, audits the request and verifies the result. It never edits an exported segment. Observe provider retry delays. A successful cache repair does not remove gaps from a past observation window.

## Evidence required for strategy research

Closed-minute analysis needs complete expected candle coverage for the intended market window. Trade-flow analysis needs continuous aggregate IDs, receipt times and source-specific provenance. Sampled top-of-book and depth can support observation studies. They cannot establish individual order priority or exact fills. Queue-sensitive scalping evaluation requires a separate capture of initial snapshots, contiguous raw depth deltas, individual trades where available, exchange and receipt timestamps, documented interruptions and replay validation against subsequent snapshots. Reject affected intervals until continuity is restored. M2 currently captures bounded aggregates and samples. No strategy, execution engine or learner consumes this replay.

## Endurance checks

The public-only soak first measures the collectors. It then shuts them down, captures each symbol into a disposable directory, verifies the persisted bytes, replays all observations and removes the directory. A run needs warm-up, minimum 95% health for each required component, at least 95% of the nominal two-second poll count, no unresolved trade or candle gaps, and verified replay for each symbol with primary candle/trade/quote/depth and backup reference observations. Individual backup percentages remain diagnostic. Inspect the longest unhealthy poll streaks and maximum interval because poll-based health can miss interruptions. A one-hour run exports at most the last hour, excluding earlier warm-up data. The soak divides the observation window into adjacent segments of at most five minutes and recomputes candle and trade gaps across segment boundaries. Unusually busy segments may still exceed a limit and fail verification. The separate export command supports smaller windows.

Use a reader with OKX support for v3 segments containing okx_spot/aud_venue. Earlier v3 readers reject that source. Kraken REST and WebSocket observations share one aud identity. Transport timing is runtime evidence and cannot be reconstructed from deduplicated archives.

Independent Reserve USDT/AUD snapshots use the existing aud_quote schema with source independent_reserve. Identity includes source so simultaneous venue samples remain separate. Read new files with this version or later. Older readers may reject this source. No migration or archive format change is required.
