# Common entry for the logon task, the watchdog and manual checks.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
& $python -B (Join-Path $PSScriptRoot 'healthcheck.py')
if ($LASTEXITCODE -ne 0) { throw "DeepTutor startup failed. See data/logs/healthcheck.log" }
