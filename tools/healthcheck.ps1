# DeepTutor watchdog: checks the local embedding service and the Web/API launcher.
# Registered as a scheduled task every 5 minutes (also safe to run by hand).
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
function Test-BackupActive {
    $lock = Join-Path $root 'data\.usb-copy.lock'
    if (-not (Test-Path -LiteralPath $lock)) { return $false }
    $backupPid = Get-Content -LiteralPath $lock -First 1 -ErrorAction SilentlyContinue
    return ($backupPid -and (Get-Process -Id $backupPid -ErrorAction SilentlyContinue))
}
if (Test-BackupActive) { return }
$logDir = Join-Path $root 'data\logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir 'healthcheck.log'

function Write-Log([string]$msg) {
    try { Add-Content -LiteralPath $log -Value ("{0} {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $msg) -Encoding ascii } catch { }
}

try {
    if ((Test-Path -LiteralPath $log) -and ((Get-Item -LiteralPath $log).Length -gt 1MB)) {
        Clear-Content -LiteralPath $log -ErrorAction SilentlyContinue
    }
} catch { }

function Test-Http([string]$url, [int]$timeoutSec = 4) {
    try {
        $r = Invoke-WebRequest -Uri $url -TimeoutSec $timeoutSec -UseBasicParsing
        return ($r.StatusCode -eq 200)
    } catch { return $false }
}

# 1) local embedding service on 127.0.0.1:8790
if (-not (Test-Http 'http://127.0.0.1:8790/health' 4)) {
    Write-Log 'embed 8790 DOWN -> restarting'
    $pyw = Join-Path $root '.venv\Scripts\pythonw.exe'
    $emb = Join-Path $root 'tools\embed_server.py'
    Start-Process -FilePath $pyw -ArgumentList @("`"$emb`"") -WindowStyle Hidden
    Start-Sleep -Seconds 5
    if (Test-Http 'http://127.0.0.1:8790/health' 5) { Write-Log 'embed restarted OK' }
    else { Write-Log 'embed restart FAILED' }
}

if (-not (Test-Http 'http://127.0.0.1:8791/health' 4)) {
    Write-Log 'speech 8791 DOWN -> restarting'
    $speech = Join-Path $root 'tools\stt_server.py'
    Start-Process -FilePath (Join-Path $root '.venv\Scripts\pythonw.exe') -ArgumentList ('"' + $speech + '"') -WindowStyle Hidden
}

# 2) DeepTutor API (8001) + frontend (3782)
$apiOk = Test-Http 'http://127.0.0.1:8001/api/system/status' 5
$webOk = Test-Http 'http://127.0.0.1:3782/' 5
if (-not ($apiOk -and $webOk)) {
    if (Test-BackupActive) { return }
    Write-Log ("web DOWN (api=$apiOk web=$webOk) -> restarting launcher")
    $exe = Join-Path $root '.venv\Scripts\deeptutor.exe'
    Start-Process -FilePath $exe -ArgumentList @('start', '--home', "`"$root`"", '--detach', '--no-browser') -WindowStyle Hidden
    Start-Sleep -Seconds 10
    $apiOk2 = Test-Http 'http://127.0.0.1:8001/api/system/status' 5
    Write-Log ("launcher restart issued (api now=$apiOk2)")
}
