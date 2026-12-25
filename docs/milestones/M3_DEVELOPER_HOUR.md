# M3 extended public market check

Run this only on a development host with normal authorised access to
all public providers. Keep the original Windows owner check. This is
the separate developer hour. No accounts with exchanges, private keys,
service subscriptions or administrator rights are needed. Do not run
two copies. Keep the computer awake and online for about 70 minutes.

## Windows PowerShell

Use a separate PowerShell window with Git access to the private repository
and 64-bit Python 3.12 installed. Paste the block and supply the reviewed
main merge revision. It checks the revision before running project code
and uses a fresh directory. Leave this window open. You can use the chat
while the check runs.

```powershell
& {
    $ErrorActionPreference = 'Stop'
    $expected = Read-Host 'Reviewed 40-character main merge revision'
    if ($expected -cnotmatch '^[a-f0-9]{40}$') { throw 'Invalid revision' }
    $dir = Join-Path $env:LOCALAPPDATA ('M3-hour-' + [guid]::NewGuid().ToString('N'))
    git clone --depth 1 --branch main https://github.com/ChrisTheITstudent/AutoTrader.git $dir
    if ($LASTEXITCODE -ne 0) { throw 'Clone failed' }
    $head = git -C $dir rev-parse HEAD
    if ($LASTEXITCODE -ne 0 -or $head -cne $expected) { throw 'Unexpected main revision' }
    Push-Location "$dir\backend"
    try {
        py -3.12 -I -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 setup failed' }
        $python = '.\.venv\Scripts\python.exe'
        & $python -I -m pip --isolated install --require-hashes --only-binary=:all: --disable-pip-version-check -r requirements-dev.lock
        if ($LASTEXITCODE -ne 0) { throw 'Locked dependencies failed' }
        Write-Host "Keep this window open. Private results in $dir\backend\logs"
        & $python -E -s -m scripts.extended_hour $expected
        $code = $LASTEXITCODE
        if (!(Test-Path .\logs\hour-summary.json)) { throw 'No final summary. Keep local files.' }
        $text = Get-Content -Raw .\logs\hour-summary.json
        $summary = $text | ConvertFrom-Json
        if ($summary.commit -cne $expected) { throw 'Summary revision mismatch' }
        $text | Set-Clipboard
        Write-Host 'Summary copied.'
        if ($code -ne 0 -or $summary.passed -ne $true) { throw 'Check incomplete or failed.' }
        Write-Host 'Hour verified. Review the results before a milestone decision.'
    } finally { Pop-Location }
}
```

## Other authorised development hosts

In a clean clone on the reviewed main revision, with the hash-locked
64-bit Python 3.12 environment active, run this from the backend directory.

```sh
python -E -s -m scripts.extended_hour REVIEWED_MAIN_SHA
```

## Read the result

Before collection, the runner checks the USDT/AUD product and parses
trade records separately at BTC Markets and CoinJar. If a request or
validation fails, `failed_check` identifies the step. No prices or
timestamps from these checks are reused by the collector.
A successful request alone cannot establish sustained access. The
collector runs with all existing providers, 250 ms depth sampling,
a temporary database, AUD 50 simulated capital and execution disabled.

The two private journals, error log, report and worker exit are kept
under the checkout's backend logs folder. Share only `hour-summary.json`
for review. An interrupted process may leave only `started.json` or
partial records. Neither counts. Keep partial runs separate. If the
initial connection fails, investigate normal provider access before a
new run. Do not disable a provider or change network security settings.

Review all 1,800 checks, 24 simulated outages and both archives. The
summary is a consistency check. It cannot independently authenticate a
file or approve milestone closure.

### Interpreting the exposure summary

In `evidence.exposure`, read `reference.symbols` separately for BTC and
ETH. An eligible backup is available during normal observation. A
fallback is a choice actually made during a simulated primary outage.
Count failed periods separately from individual observations without a
price. Period 1 covers the first five minutes.

Under `aud`, each of the twelve periods contains 150 scheduled samples.
Compare usable quotes and aligned trades separately. A fresh quote can
be rejected because providers disagree. When neither quote is fresh,
an aligned trade cannot fill that gap. A positive `trailing_joint_gap_polls`
means the run ended before a fresh quote returned. The quote margin is
the usable count minus 1,711. Exactly 1,710 usable quotes fails.
These diagnostics do not change any pass condition.

`missing_aud_venue_events` lists required AUD trade venues absent from
each verified archive. An empty list means all required venues appeared.
An unverified archive has no entry and still fails. A missing event alone
does not identify a provider outage.

### Check a shared summary

Engineering can screen a reported success from the single summary
file. The owner need only share the aggregate JSON copied at the end.
Use the original revision of the run, even if the review code has
since changed. For the Windows developer hour started on #68, run
this offline from a backend containing the checker.

```sh
python -E -s -m scripts.review_hour_summary logs/hour-summary.json 00f22b079aaf80feaa132c6dd96468a8271919e1
```

Exit 0 means the reported success is internally consistent. The
checker tests both reported exit values, 1,800 scheduled checks,
24 outage exercises, the twelve five-minute periods, provider totals,
available archive counts and fault-test evidence. Review periods are
numbered from one. Report a weak period even if the whole hour met
its thresholds. Examine ETH backup coverage, reliance on OKX, price
disagreements and any gap still open at the end.

Exit 2 means the file did not support a consistent success claim.
This includes honest failures. Check the recorded stage and failure
details before deciding how to proceed. An aggregate file cannot prove
its origin, the actual process exit, the integrity of private journals
or the quality of archive contents. For discrepancies, recheck the
originals locally. Neither command closes the milestone.

### Recheck an existing portable result

Keep the original checkout and logs untouched. From a separate reviewed
backend with the locked Python environment active, use the original
logs folder and original merge revision. This works for a completed
portable run from #66 as well. It makes no network requests.

```powershell
$folder = Read-Host 'Original backend logs folder'
$revision = Read-Host 'Original 40-character merge revision'
python -E -s -m scripts.review_saved_hour "$folder" $revision
```

Exit 0 means the checks passed. Exit 1 means a completed failure.
Exit 2 means the evidence is incomplete or inconsistent. Retain raw
files locally. Only share the aggregate result. Engineering runs made
with the separate diagnostic command require their own evidence review.

### Inspect an interrupted hour

First confirm the worker has stopped. From a reviewed backend with the
locked Python environment active, point this command at just one logs
folder. It reads two private journals without restarting any service.

```powershell
$folder = Read-Host 'Interrupted backend logs folder'
python -E -s -m scripts.review_interrupted_hour "$folder"
```

Exit 1 reports an incomplete run. The last checkpoint counts only
observations recorded by the minute check. The separate shadow count
can be higher because that file records each observation immediately.
Never add these counts together. Exit 2 means the files were unsuitable
for interruption review. Use the completed-run procedure for finished
hours. This command cannot return an acceptance pass or infer why the
worker stopped. Keep the original logs private.
