# M3 operational acceptance

M3 remains open. A successful owner report is evidence for one Windows host, revision and interval. No paper strategy, broker adapter, live execution or learning is activated.

| Check | Evidence or condition |
|---|---|
| Sustained pacing | 180 synthetic decisions at 10-second start intervals over 1,800 real seconds. Reject a missed slot. Require completion before 1,860 seconds. |
| Recovery | Pause after decision 61 with inventory, reconnect and interrupt transaction 121 between balance update and journal insertion. Check checkpoint 120, resume and reverify all records. |
| Accounting | Independently check the 180 prices, 293 ms modeled observation delay, fees, cost basis, units, cash and realized AUD. The flat ending balance must equal AUD 46.14029420. |
| Resource profile | Record process CPU seconds, peak working sets, ledger file size, scheduling lag and peak temporary market database size. Inspect host headroom manually. No peak memory budget has been accepted. |
| Market availability | Concurrent public-only M2 soak with 250 ms depth sampling target. Apply existing M2 owner checks and compare the completed journal with the final JSON. Keep both child exit codes. |
| Separate checks | Emergency stop, PostgreSQL rollback, passive crossing, fee stress, cancellations and compatibility remain covered separately. The paced synthetic workload does not consume the concurrent market stream. |
| Remaining work | Review actual Windows evidence, longer and adverse-market runs, resource usage and failure handling. Retain all existing M0 gates. |

## Windows verification after merge

Use a fresh private clone and the reviewed main merge SHA. Keep the PC online and awake for about 30 minutes plus setup and review. The worker timeout is 40 minutes per process. Do not run another soak from that checkout. The temporary virtual environment uses the project's hash-locked dependencies. The commands retain the environment and evidence under a unique local folder. No administrator privileges, Docker, exchange account or trading credentials are needed.

```powershell
& {
    $ErrorActionPreference = 'Stop'
    $expected = Read-Host 'Enter the approved 40-character main merge SHA'
    if ($expected -cnotmatch '^[0-9a-f]{40}$') { throw 'Invalid SHA' }
    $dir = Join-Path $env:LOCALAPPDATA ("M3-" + [guid]::NewGuid().ToString('N'))
    git clone --depth 1 --branch main https://github.com/ChrisTheITstudent/AutoTrader.git $dir
    if ($LASTEXITCODE -ne 0) { throw 'Clone failed' }
    $head = git -C $dir rev-parse HEAD
    if ($LASTEXITCODE -ne 0 -or $head -ne $expected) { throw 'Unexpected main revision' }
    Push-Location "$dir\backend"
    try {
        py -3.12 -I -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 setup failed' }
        $python = Join-Path $PWD '.venv\Scripts\python.exe'
        & $python -I -m pip --isolated install --require-hashes --only-binary=:all: --disable-pip-version-check -r requirements-dev.lock
        if ($LASTEXITCODE -ne 0) { throw 'Locked dependency setup failed' }
        & $python -E -s -m scripts.owner_m3 $expected
        $exitCode = $LASTEXITCODE
        $files = @(Get-ChildItem .\logs\m3-*\report.json -File)
        if ($files.Count -ne 1) { throw 'Keep the console and local logs for diagnosis' }
        $json = Get-Content -Raw -LiteralPath $files[0].FullName
        $report = $json | ConvertFrom-Json
        if ($report.commit -ne $expected) { throw 'Report revision mismatch' }
        $json | Set-Clipboard
        Write-Host "Copied report. Exit $exitCode. Passed $($report.passed)"
        if ($exitCode -ne 0 -or $report.passed -ne $true) { Write-Warning 'Verification incomplete or failed' }
    } finally {
        Pop-Location
    }
}
```

Share only the report for review. Keep the database, console and journal private. A failed or interrupted test must remain identifiable. Do not reuse the evidence directory or combine different runs. A failed worker, unmatched journal, changed checkout or missing evidence prevents a pass. The owner command is Windows-specific. A developer can run the paced component alone from backend with `python -m scripts.paper_wall`.

## Linux evidence on 22 December 2026

The 1,800-second public-only Linux run at a 250 ms depth target passed the M2 aggregate checks with 900/900 polls. Archive checks passed for 24,974 BTC and 21,158 ETH events. Depth was healthy on 892 polls with one resync, no sequence gaps and no unrepaired trade gaps. CPU time was 91.32 seconds and peak temporary database size was 31,248,384 bytes. Sampled process peak resident memory was 134,680 KiB. These observations describe one environment only.

Usable AUD quotes covered 872/900 polls including 114 from backup. Trade coverage was exactly 855/900, comprising 767 Kraken and 88 CoinJar selections. Of the 45 missing trade conversions, 16 had unavailable or unaligned symbol inputs, one lacked fresh trades and 28 were disagreements. The run ended with an open gap spanning 54.001 seconds between observed misses. The last five-minute interval provided only 122/150 trade conversions. No evidence of subsequent recovery is available in that window. Review the end gap and require follow-up evidence before operational sign-off. The Windows report surfaces an open gap and exact-minimum coverage as separate review flags. Existing pass thresholds are unchanged.

## Provider recovery follow-up - 22 December 2026

The Windows command above now keeps worker stderr locally in separate .err files.
Share only report.json. Inspect async_error_lines and review_flags. Fatal callback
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
