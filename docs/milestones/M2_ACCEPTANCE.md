# M2 infrastructure acceptance matrix

M2 is not complete. Scope is public-data-only, initially crypto BTCUSDT/ETHUSDT. PRs #2 through #9 accepted. Independent AUD trades in review.

| Gate | Current evidence / remaining task |
|---|---|
| Normalised candles and bounded history recovery | Accepted #2/#3. Test freshness, duplicate IDs and missing intervals. |
| Higher-resolution trade and top-of-book collection | Accepted #3. Aggregate trades and sampled quotes, not individual executions. |
| Sequence-validated depth and resync | Accepted #4. Known-region sampled top-20, not full raw depth archive. |
| Stored candle coverage and native quote/AUD provenance | Accepted #4. Reference is indicative, not a conversion. |
| Independent same-instrument provider | #5 accepted; #6 adds OKX spot stream, per-venue qualification, source-specific cache. |
| Failover / recovery / disagreement | #5 accepted; #6 adds independently qualified backups, backup loss/switch, reconnect, cross-backup disagreement tests; always reference-only, never venue execution substitution. |
| Migrated SQLite and PostgreSQL persistence, offline CI | 0008 adds a separate sampled USDT/AUD trade table. Verify duplicate insertion and replay on both engines. |
| Operational runtime and redundancy readiness | Run 30-minute public-only soak on owner Windows/network; 95% poll health for each component, including at least one explicitly qualified backup for every configured symbol; individual venue metrics are diagnostic; if unmet, investigate without lowering safety thresholds. |
| Archive and replay expectations | [Archive specification and replay tests](M2_REPLAY.md) cover observed data, source isolation, delayed arrivals and integrity. Raw tick and depth replay remains outside current coverage. |
| Broader provider and market coverage | Other quote currencies, ASX/US shares, ETFs, commodities, forex planned under M12; no coverage claim for them. |
| Audit and production hardening | Lifecycle audit events exist; tamper evidence, backup restoration, authentication and operational monitoring remain future M11 requirements. |
| Review and merge | Exact reviewed head, all required CI jobs successful and explicit owner approval. |

## Additional operational evidence

- Preserve the 95% trade-only AUD threshold. Check `trade_only_aud_gate_passed` as well as combined indicative AUD health. An indicative midpoint cannot rescue a failed trade gate. Inspect `midpoint_selected_polls` and quote freshness separately.
- Verify both symbols have primary and backup observations and sampled AUD quotes. Any missing full candle minute, internal aggregate ID gap or failed archive round trip fails the soak. A window containing no full minute gives no evidence of candle completeness.
- A developer run cannot close owner-host acceptance. Record the commit, environment, duration, health, missing ranges, outages and availability of qualified backup references. Investigate failed gates before closing M2.

- The soak opts into all four additional trade feeds. Verify `aud_trade_source_polls` sums to the healthy trade-only poll count. Midpoint-only polls receive no credit. Inspect `aud_backup_fresh_polls` and `aud_disagreement_polls` separately. A fresh but uncorroborated backup is excluded. Checkpoint lines on stderr every five minutes are partial diagnostics only.
- Windows verification also requires a replayed trade observation from each additional provider in both symbol archives. Stored stale observations prove collection only. They cannot satisfy freshness gates. Distinguish drill results for BTC and ETH price selection from observed AUD failover.

## Operational acceptance on the owner's Windows PC

Run after the operational changes merge, from the root of a clean AutoTrader checkout on main. Keep the PC awake and connected for at least 30 minutes plus setup and replay. A free network connection to the configured public market feeds, Git, the Python launcher and 64-bit Python 3.12 are required. The commands update the local branch by fast-forward only and copy the evidence JSON to the clipboard. They never push a change or submit results.

```powershell
if ((git branch --show-current) -ne 'main' -or (git status --porcelain)) {
    throw 'Use a clean AutoTrader checkout on main.'
}
git pull --ff-only origin main
if ($LASTEXITCODE -ne 0) { throw 'Unable to update main.' }
$report = py -3.12 -I backend\scripts\acceptance.py
$checkExit = $LASTEXITCODE
if ($report) {
    $report | Set-Clipboard
    $report | ConvertFrom-Json | Select-Object commit, owner_check_passed, failures
}
if ($checkExit -ne 0) { throw 'M2 verification did not pass. Keep the report for diagnosis.' }
```

The runner checks the local main branch against the locally recorded origin/main before and after collection. It creates a disposable environment with hash-verified wheels, strips inherited AutoTrader and Python configuration, uses a new SQLite database and deletes temporary resources. The evidence file remains under backend/logs, excluded from Git and the Docker build. Keep it private. It contains the commit, OS family, Python version, counters, timestamps and segment checksums. It contains no raw market records. Share only the generated JSON for review. A failed setup or changed checkout can prevent report creation.

Exit 0 means the local Windows evidence passed. Exit 1 means completed evidence failed a check. Exit 2 means setup or verification could not finish. A report is local evidence without cryptographic attestation. Review it against the intended merged commit before closing M2.

## Recovery and sustained readiness

A separate copy of the reference policy starts without agreements in each of six five-minute periods. It observes current public trades, waits for independent qualification and then withholds the primary for ten seconds starting from the arming poll. The collector continues to see all feeds. The exercise verifies sampled decisions, not physical network reconnection. It cannot change real selections or authorise execution.

Each symbol needs at least three successful fallback samples during the simulated loss, zero unavailable loss samples and primary recovery after the existing five-second hold within 30 seconds of restoring input. A missed exercise fails verification. The 30-second diagnostic bound and minimum sample count apply to tests only. Check the actual fallback counters independently. Each period reports eligible polls by venue, simultaneous availability, uncovered polls and reasons. A backup can be connected but its trades too old to use.

The existing 95% health gates remain, including trade-only AUD. A standard 30-minute run requires at least 855 polls. Check `passed` for collector and archive results, `drills_passed` for isolated recovery, and `operational_passed` for a full developer run. Only the Windows wrapper reports `owner_check_passed`. A clean developer run leaves owner verification open.

## AUD diagnostics

Reconcile six five-minute windows with total polls, usable trades, usable midpoint conversions and unavailable conversions on Windows. Midpoint selection can exceed usable midpoint conversions when a symbol price is stale. Require stream observation during the run. REST and stream counts must sum to Kraken selections. Read the matched sample size alongside latency. No matched IDs means latency is unknown. Keep the existing aggregate gates and examine weak windows separately.

For a longer developer check, run `python -m scripts.market_data_soak --seconds 3600 --warmup-seconds 60` from backend in the development environment. Inspect all twelve periods and both symbol archives. A developer pass leaves the independent Windows run above outstanding.

## Diagnosing extended AUD runs

From backend with the development environment active, run the following for a separate developer check.

```shell
python -m scripts.market_data_soak --seconds 3600 --warmup-seconds 60 --journal
```

The optional journal writes a unique JSON Lines file to backend/logs, excluded from Git and Docker. Keep it private. Each complete line contains a start marker, a cumulative partial snapshot after a minute boundary, or the final report after archive checks. A sudden shutdown can truncate the last line. Never add cumulative snapshots together, splice runs or count a partial file as a pass. Check the final operational_passed flag and process exit separately. Windows owner acceptance remains a separate check.

Each measured poll receives exactly one AUD outcome. Primary and backup count usable trade conversions. The remaining outcomes classify disagreement, unavailable or misaligned symbol prices, unconfirmed fresh backups, or absence of a fresh trade with all feeds observing or at least one impaired. Observing means the worker reports that state. It cannot prove venue liquidity or distinguish every upstream outage from inactivity. The two Kraken transports count once. A fresh backup can be useful for corroboration without being selected.

A gap starts on a failed trade poll and closes on a usable trade. Its observed span runs from the first to the last consecutive failed sample. An isolated miss spans zero milliseconds and still counts as a gap. A final open gap is right-censored. These diagnostics never change eligibility, sampling thresholds or the acceptance decision.

The Windows acceptance wrapper enables the journal automatically. Keep the timestamped journal and the corresponding owner result separate. Only the latter includes checkout and owner-host checks. The wrapper reconciles total observations and primary and backup outcomes with independent counters, checks that selections never exceed fresh observations and freshness never exceeds observing polls, and rejects unknown venues or outcomes. An interrupted run must start again from zero.

## Interpreting recovery evidence

Read quote_recovery and venue_recovery in minute checkpoints or final_quality_counters in the completed report. Counts cover worker lifetime including warmup. Compare expired_snapshots to same_socket_recoveries. Zero expired snapshots means the opening recovery path was not exercised by the venue. A retry counts a scheduled reconnect. Several failed polls may precede one venue recovery. Quote freshness is measured separately over the timed polls. Examine it even if the 95% trade-only gate passes. No run establishes a causal improvement without comparable market conditions.

## Quote coverage requirement

Public checks enable both quote feeds. Require strictly more than 95% usable USDT/AUD quote polls over the measured interval, separately from the existing trade-only gate of at least 95%. Compare raw counts before rounding. Each eligible poll counts once. quote_primary plus quote_backup must equal quote_usable. The legacy aud_quote counter measures raw Kraken freshness. book_fresh measures raw Independent Reserve freshness. Raw figures can overlap. Neither feed receives usable credit on disagreement. Retain both source identities in both replay archives. Owner verification independently checks the totals and requires a fresh backup observation. Always report individual sources and gaps even when combined availability passes.
