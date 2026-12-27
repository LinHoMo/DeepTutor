# DeepTutor weekly memory consolidation: starts an "update" run for the
# surfaces that accumulate conversation traces (L2 chat/kb, L3 recent/profile/scope).
# Runs are async on the backend; failures are logged and never crash the task.
$root = Split-Path -Parent $PSScriptRoot
$base = 'http://127.0.0.1:8001'
$log = Join-Path $root 'data\logs\memory-consolidate.log'

function Write-Log([string]$msg) {
    try { Add-Content -LiteralPath $log -Value ("{0} {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $msg) -Encoding ascii } catch { }
}

try {
    $st = Invoke-WebRequest -Uri "$base/api/system/status" -TimeoutSec 5 -UseBasicParsing
    if ($st.StatusCode -ne 200) { throw "status $($st.StatusCode)" }
} catch {
    Write-Log "skip: API not reachable ($($_.Exception.Message))"
    exit 0
}

$pairs = @(@('L2', 'chat'), @('L2', 'kb'), @('L3', 'recent'), @('L3', 'profile'), @('L3', 'scope'))
foreach ($p in $pairs) {
    $body = @{ layer = $p[0]; key = $p[1]; mode = 'update'; language = 'zh' } | ConvertTo-Json -Compress
    try {
        $bytes = [Text.Encoding]::UTF8.GetBytes($body)
        $r = Invoke-RestMethod -Method Post -Uri "$base/api/memory/runs/start" -ContentType 'application/json' -Body $bytes -TimeoutSec 30
        Write-Log ("started " + $p[0] + "/" + $p[1] + " run=" + $r.run_id)
    } catch {
        Write-Log ("FAILED " + $p[0] + "/" + $p[1] + " : " + $_.Exception.Message)
    }
    Start-Sleep -Seconds 2
}