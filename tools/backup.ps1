# DeepTutor weekly light backup: zips the small, irreplaceable pieces (configs,
# docs, tools, memory, settings, workspace, KB config + all KB metadata/raw
# except heat-final's 60 MB of source slides, consistent SQLite copies).
# Models, index versions, runtime caches, heat-final raw and the 1.73 GB
# data\source_materials originals are excluded; use the full cold copy in
# docs\迁移与备份指南.md before migrating a machine or as the archive of originals.
param(
    [string]$Destination = (Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'DeepTutorBackup'),
    [int]$Keep = 8
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $root 'data\logs'
New-Item -ItemType Directory -Force -Path $logDir, $Destination | Out-Null
$log = Join-Path $logDir 'backup.log'

function Write-Log([string]$msg) {
    try { Add-Content -LiteralPath $log -Value ("{0} {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $msg) -Encoding ascii } catch { }
}

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$stage = Join-Path $env:TEMP ("deeptutor-backup-" + $stamp)
New-Item -ItemType Directory -Force -Path $stage | Out-Null

try {
    foreach ($rel in @('setup.json', 'embedding-setup.json', 'requirements.lock', 'docs', 'tools', 'data\user\settings', 'data\user\workspace', 'data\user\workspaces', 'data\memory', 'data\partners', 'data\cron')) {
        $src = Join-Path $root $rel
        if (Test-Path -LiteralPath $src) { Copy-Item -LiteralPath $src -Destination $stage -Recurse -Force }
    }

    $kbSrc = Join-Path $root 'data\knowledge_bases'
    $kbStage = Join-Path $stage 'knowledge_bases'
    New-Item -ItemType Directory -Force -Path $kbStage | Out-Null
    Copy-Item -LiteralPath (Join-Path $kbSrc 'kb_config.json') -Destination $kbStage -Force
    # Every KB keeps its metadata.json; raw files are included except heat-final's
    # ~60 MB of source slides/PDFs (originals are in data\source_materials\heat-final
    # and the full cold copy includes them; weekly zip omits source_materials too).
    $skipRaw = @('heat-final')
    Get-ChildItem -LiteralPath $kbSrc -Directory | ForEach-Object {
        $kbName = $_.Name
        $meta = Join-Path $_.FullName 'metadata.json'
        if (Test-Path -LiteralPath $meta) {
            $dst = Join-Path $kbStage $kbName
            New-Item -ItemType Directory -Force -Path $dst | Out-Null
            Copy-Item -LiteralPath $meta -Destination $dst -Force
        }
        $raw = Join-Path $_.FullName 'raw'
        if ((Test-Path -LiteralPath $raw) -and ($skipRaw -notcontains $kbName)) {
            $dst = Join-Path $kbStage $kbName
            New-Item -ItemType Directory -Force -Path $dst | Out-Null
            Copy-Item -LiteralPath $raw -Destination $dst -Recurse -Force
        }
    }

    # Consistent SQLite copies (the live databases may be in WAL/being written).
    $py = Join-Path $root '.venv\Scripts\python.exe'
    $helper = Join-Path $stage '_sqlite_backup.py'
    @'
import sqlite3, sys
src, dst = sys.argv[1], sys.argv[2]
con = sqlite3.connect("file:%s?mode=ro" % src, uri=True)
out = sqlite3.connect(dst)
con.backup(out)
out.close(); con.close()
'@ | Set-Content -LiteralPath $helper -Encoding ascii
    & $py $helper (Join-Path $root 'data\user\chat_history.db') (Join-Path $stage 'data_user_chat_history.db')
    & $py $helper (Join-Path $root 'data\user\usage.sqlite3') (Join-Path $stage 'data_user_usage.sqlite3')
    Remove-Item -LiteralPath $helper -Force -ErrorAction SilentlyContinue

    $zip = Join-Path $Destination ("deeptutor-backup-" + $stamp + ".zip")
    Compress-Archive -Path (Join-Path $stage '*') -DestinationPath $zip -CompressionLevel Optimal
    $mb = [math]::Round((Get-Item -LiteralPath $zip).Length / 1MB, 2)
    Write-Log ("backup OK: $zip ($mb MB)")

    # Keep one long-term snapshot per month (the first successful backup of the month).
    $monthlyDir = Join-Path $Destination 'monthly'
    New-Item -ItemType Directory -Force -Path $monthlyDir | Out-Null
    $monthlyZip = Join-Path $monthlyDir ("deeptutor-backup-" + (Get-Date -Format 'yyyy-MM') + ".zip")
    if (-not (Test-Path -LiteralPath $monthlyZip)) {
        Copy-Item -LiteralPath $zip -Destination $monthlyZip -Force
        Write-Log ("monthly snapshot kept: $monthlyZip")
    }

    Get-ChildItem -LiteralPath $Destination -Filter 'deeptutor-backup-*.zip' |
        Sort-Object Name -Descending | Select-Object -Skip $Keep |
        ForEach-Object { Remove-Item -LiteralPath $_.FullName -Force; Write-Log ("pruned old backup: " + $_.Name) }
}
catch {
    Write-Log ("backup FAILED: " + $_.Exception.Message)
    throw
}
finally {
    Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
}