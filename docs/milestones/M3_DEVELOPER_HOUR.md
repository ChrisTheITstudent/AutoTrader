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

The initial check verifies the BTC Markets spot pair and parses recent
trade records. It supplies no price or age credit to the collector.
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
