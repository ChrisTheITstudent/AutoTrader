# M2 infrastructure acceptance matrix

M2 passed owner-host acceptance on 21 December 2026. PRs #2 through #16 are merged. The current release covers public BTCUSDT and ETHUSDT market data with indicative AUD conversions. No broker connection or order execution is part of this review.

### Windows acceptance on 21 December 2026

The owner report for `78ffa6389225aecf9fc65ff478fd7085d971935e` (Windows, Python 3.12.2) passed the repository evaluator with no failures. The previous #14 run recorded 808 polls and failed sampling. The new run recorded 900 of 900 scheduled polls in 1,800 seconds, 150 in each five-minute interval. No slots were missed. The longest interval was 3.75 seconds.

| Observation | Result |
|---|---|
| Candles, microstructure, depth, AUD and reference | Each healthy at 900/900 polls. No depth sequence gaps or resyncs. |
| USDT/AUD quotes | Kraken supplied 866/900 (96.22%). Independent Reserve covered the other 34. Combined coverage was 100%. One quote retry was recorded. |
| USDT/AUD trades | Kraken supplied 900/900. No midpoint selections or disagreements. This run did not exercise AUD trade failover. |
| Secondary reference readiness | OKX qualified at 900/900 polls and Kraken at 130/900. All 12 simulated loss drills passed across both symbols. |
| Archive replay | Seven verified segments per symbol. BTCUSDT recorded 20,280 events and ETHUSDT 11,235. Each covered all 29 expected full minutes with no reported internal aggregate trade ID gaps. |

Review used the supplied summary JSON and the acceptance logic at the tested revision. The private journal and local reviewer exit code were unavailable for independent cross-checking. Polls describe a single window. They cannot establish continuous availability or complete tick history. Monitor Kraken reference eligibility and dependence on OKX in future runs. Paper execution, live execution and learning remained disabled.

### Developer evidence as of 21 December 2026

The [first independent quote run](https://github.com/ChrisTheITstudent/AutoTrader/pull/14#issuecomment-7900246564) on the tree merged at `6b1dbc5944cde4076ca763e4af81898a9c1f886e` produced 1,783 usable quotes in 1,789 polls. Independent Reserve covered 26 of 32 Kraken gaps. Six polls lacked usable quotes. All 24 isolated loss exercises and both replay checks passed. The owner must still verify the local Windows system and network. Record each interval separately, including failed runs.

### Gate review

| Gate | Current evidence / remaining task |
|---|---|
| Normalised candles and bounded history recovery | Accepted #2/#3. Test freshness, duplicate IDs and missing intervals. |
| Higher-resolution trade and top-of-book collection | Accepted #3. Aggregate trades and sampled quotes, not individual executions. |
| Sequence-validated depth and resync | Accepted #4. Known-region sampled top-20, not full raw depth archive. |
| Stored candle coverage and native quote/AUD provenance | Accepted #4. Reference is indicative, not a conversion. |
| Independent same-instrument provider | #5 accepted; #6 adds OKX spot stream, per-venue qualification, source-specific cache. |
| Failover / recovery / disagreement | #5 accepted; #6 adds independently qualified backups, backup loss/switch, reconnect, cross-backup disagreement tests; always reference-only, never venue execution substitution. |
| Migrated SQLite and PostgreSQL persistence, offline CI | 0008 adds a separate sampled USDT/AUD trade table. Duplicate insertion and multi-source replay were tested locally on SQLite and in Compose CI on PostgreSQL. |
| USDT/AUD quotes and trades | #10 through #14 added separate venue identities, recovery checks, and Independent Reserve order book fallback. Require usable quotes strictly above 95% and trade-based conversions at least 95%. |
| Operational runtime and redundancy readiness | Run 30-minute public-only soak on owner Windows/network; 95% poll health for each component, including at least one explicitly qualified backup for every configured symbol; individual venue metrics are diagnostic; if unmet, investigate without lowering safety thresholds. |
| Archive and replay expectations | [Archive specification and replay tests](M2_REPLAY.md) cover observed data, source isolation, delayed arrivals and integrity. Raw tick and depth replay remains outside current coverage. |
| Broader provider and market coverage | [M12](M12.md) illustrates other quote currencies, ASX and US shares, ETFs, commodities and forex with synthetic examples only. The original provider coverage remains unchanged. |
| Audit and production hardening | Lifecycle audit events exist; tamper evidence, backup restoration, authentication and operational monitoring were carried into [M11](M11.md) for synthetic local verification. Production controls remain outstanding. |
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

## Isolated Windows checkout for the reviewed release

Use this alternative from PowerShell if the existing checkout contains local work or is on another branch. It requires Git access to the private repository and the Windows Python 3.12 launcher. The exact revision check stops if main has advanced. Use the intended reviewed revision for any future check. No administrator privileges or Docker are required. Allow setup and replay time in addition to the 30-minute observation.

```powershell
& {
    $ErrorActionPreference = 'Stop'
    $expected = Read-Host 'Enter the full reviewed main SHA for this run'
    if ($expected -cnotmatch '^[0-9a-f]{40}$') { throw 'Invalid revision' }
    py -3.12 -I -c "import struct,sys; sys.exit(struct.calcsize('P') != 8)"
    if ($LASTEXITCODE -ne 0) { throw '64-bit Python 3.12 required' }
    $dir = Join-Path $env:LOCALAPPDATA ("M2-" + [guid]::NewGuid().ToString('N').Substring(0,10))
    git clone --depth 1 --branch main https://github.com/ChrisTheITstudent/AutoTrader.git $dir
    if ($LASTEXITCODE -ne 0) { throw 'Private clone failed' }
    $head = git -C $dir rev-parse HEAD
    if ($LASTEXITCODE -ne 0 -or $head -ne $expected) { throw 'Unexpected main revision' }
    Write-Host "Evidence folder $dir\backend\logs"
    $json = py -3.12 -I "$dir\backend\scripts\acceptance.py"
    $code = $LASTEXITCODE
    if ($json) {
        $report = $json | ConvertFrom-Json
        if ($report.commit -ne $expected) { throw 'Unexpected report revision' }
        $json | Set-Clipboard
        $report | Select-Object commit,owner_check_passed,failures
    }
    if (!$json -or $code -ne 0 -or !$report.owner_check_passed) { throw 'Keep the diagnostics for review' }
}
```

The clone and logs remain local. Keep the logs private. Setup failures may leave no report. Share only the generated report for assessment. Check the returned commit, failures and exit status. Inspect the individual gates above before recording a milestone decision. A later change to collector or acceptance logic requires fresh evidence for the changed code.

## Offline journal review

From backend with Python 3.12, run `python -m scripts.review_evidence logs/soak-<timestamp>.jsonl` using the actual path. For an owner run add `--owner logs/m2-<timestamp>.json --commit <expected-full-sha>`. The two timestamps differ. Match the journal and report from one run. This tool reads data offline and does not modify the collector, rerun the feeds or upload results.

Use the window counts to compare observed Kraken USDT/AUD stream activity, quote fallback and trade availability. Updates measure observed activity and cannot establish changes in market volatility. The first interval omits update count because the cumulative counter includes warmup. Checkpoint boundaries may differ from the exact collector windows by a poll. A weak window is diagnostic and must be reported separately from aggregate eligibility.

The reviewer requires one complete 30- or 60-minute journal with ordered minute samples. It rejects missing or duplicate checkpoints, saturated rolling update counts, inconsistent counters, non-finite data, duplicate JSON keys and mismatched reports. Exit 0 indicates consistent reported success for the supplied inputs, 1 a failed result and 2 an incomplete review. A developer journal alone cannot demonstrate a Windows pass. Local reports are evidence, not independently authenticated host records.
