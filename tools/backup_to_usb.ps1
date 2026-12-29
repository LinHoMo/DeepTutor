# DeepTutor on-demand backup to a removable USB drive.
# Mirrors the project (excluding the rebuildable .venv) to
# <USB>\Backup\DeepTutorBackup\DeepTutor. Applications have separate folders
# in Backup. Legacy/custom destinations keep their Environment layout.
param(
    [string]$Drive = "",
    [string]$BackupFolderName = "DeepTutorBackup",
    [switch]$SkipStop,
    [switch]$NoRestart
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$exe = Join-Path $root ".venv\Scripts\deeptutor.exe"
$python = Join-Path $root ".venv\Scripts\python.exe"
$verify = Join-Path $PSScriptRoot "verify_usb.py"
$lock = Join-Path $root "data\.usb-copy.lock"
if ($BackupFolderName -notmatch '^[a-zA-Z0-9_-]+$') { throw 'Expected a dedicated USB folder name.' }

function Invoke-Robocopy([string]$src, [string]$dst, [string[]]$extra = @()) {
    $rcArgs = @($src, $dst, "/E", "/FFT", "/XJ", "/R:2", "/W:2", "/NFL", "/NDL", "/NP", "/NJH", "/NJS", "/COPY:DAT", "/DCOPY:T") + $extra
    & robocopy.exe @rcArgs | Out-Null
    return $LASTEXITCODE
}

function Get-BackupRoot([string]$volumeRoot) {
    $direct = Join-Path $volumeRoot $BackupFolderName
    if ($BackupFolderName -ne 'DeepTutorBackup') { return $direct }

    $nested = Join-Path $volumeRoot 'Backup\DeepTutorBackup'
    # Continue an existing snapshot on drives that still use the original layout.
    if (-not (Test-Path -LiteralPath $nested) -and (Test-Path -LiteralPath (Join-Path $direct '.usb-backup-root') -PathType Leaf)) {
        return $direct
    }
    return $nested
}

# 1) Locate the removable USB drive.
$vol = $null
if ($Drive) {
    $letter = $Drive.TrimEnd([char[]]@('\', ':', ' '))
    $vol = Get-Volume -DriveLetter $letter -ErrorAction Stop
} else {
    $vols = @(Get-Volume | Where-Object { $_.DriveType -eq 'Removable' -and $_.DriveLetter })
    if ($vols.Count -eq 0) { throw "No removable USB drive with a drive letter found. Insert the USB drive first." }
    $withMarker = @($vols | Where-Object {
        $candidate = Get-BackupRoot ("{0}:\" -f $_.DriveLetter)
        Test-Path -LiteralPath (Join-Path $candidate '.usb-backup-root') -PathType Leaf
    })
    if ($withMarker.Count -eq 1) { $vol = $withMarker[0] }
    elseif ($vols.Count -eq 1) { $vol = $vols[0] }
    else { throw "Multiple removable drives found. Pass -Drive D: (or the right drive letter)." }
}
if ($vol.DriveType -ne 'Removable') { throw 'Expected a removable USB drive.' }
$driveRoot = "$($vol.DriveLetter):\"
$backupRoot = Get-BackupRoot $driveRoot
$grouped = $backupRoot -eq (Join-Path $driveRoot 'Backup\DeepTutorBackup')
$dstProject = Join-Path $backupRoot "DeepTutor"
$envRoot = Join-Path $backupRoot "Environment"
foreach ($directory in @((Split-Path -Parent $backupRoot), $backupRoot, $dstProject, $envRoot)) {
    if ((Test-Path -LiteralPath $directory) -and ((Get-Item -LiteralPath $directory).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Unexpected linked backup location: $directory"
    }
}
if (-not (Test-Path -LiteralPath $backupRoot)) {
    New-Item -ItemType Directory -Force -Path $backupRoot | Out-Null
}
$marker = Join-Path $backupRoot ".usb-backup-root"
if (-not (Test-Path -LiteralPath $marker)) {
    if (Get-ChildItem -Force -LiteralPath $backupRoot) { throw 'Nonempty USB folder has no backup marker.' }
    Set-Content -LiteralPath $marker -Encoding UTF8 -Value ("DeepTutor USB backup root`r`nCreated: " + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz'))
}

$srcStats = @(Get-ChildItem -LiteralPath $root -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -notin @('.venv','tmp') } | ForEach-Object {
    if ($_.PSIsContainer) { Get-ChildItem -LiteralPath $_.FullName -Recurse -File -Force -ErrorAction SilentlyContinue }
    else { $_ }
}) | Measure-Object Length -Sum
$margin = 500MB
if ($vol.SizeRemaining -lt ($srcStats.Sum + $margin)) {
    throw ("Not enough free space on {0}: need about {1:N1} GB, free {2:N1} GB" -f $driveRoot, (($srcStats.Sum + $margin) / 1GB), ($vol.SizeRemaining / 1GB))
}
Write-Output ("Target USB: {0} -> {1}" -f $driveRoot, $backupRoot)
Write-Output ("Source project: {0} files, {1:N1} MB" -f $srcStats.Count, ($srcStats.Sum / 1MB))

# Pre-copy large static trees before the short offline snapshot. Never purge during this pass.
foreach ($tree in @('models', 'data\source_materials', 'data\user\workspace\reading', 'data\user\workspace\book')) {
    $src = Join-Path $root $tree
    if (-not (Test-Path -LiteralPath $src)) { throw "Missing project tree: $tree" }
    Write-Output "Pre-copy: $tree"
    $rc = Invoke-Robocopy $src (Join-Path $dstProject $tree) @('/MT:8', '/XC', '/XN', '/XO', '/XF', '*.sqlite*', '*.db*', '*.pyc')
    if ($rc -ge 8) { throw "Pre-copy failed with exit code $rc" }
}

$lockFile = [IO.File]::Open($lock, 'Create', 'Write', 'Read')
try {
    $bytes = [Text.Encoding]::ASCII.GetBytes([string]$PID)
    $lockFile.Write($bytes, 0, $bytes.Length)
    $lockFile.Flush()
    if ($grouped) {
        & $python -B (Join-Path $PSScriptRoot 'backup_apps.py') $backupRoot
        if ($LASTEXITCODE -ne 0) { throw 'Application backup failed.' }
    }
    if (-not $SkipStop) {
        Write-Output 'Stopping DeepTutor...'
        & $exe stop --home $root | Out-Null
    }
    if (Get-NetTCPConnection -State Listen -LocalPort 3782,8001 -ErrorAction SilentlyContinue) {
        throw 'DeepTutor is still running. Stop it before copying databases.'
    }
    foreach ($attempt in 1..2) {
        & $python -B $verify capture $backupRoot
        if ($LASTEXITCODE -ne 0) { throw 'Snapshot inventory failed.' }
        Write-Output 'Mirroring the stopped project...'
        $rc = Invoke-Robocopy $root $dstProject @('/PURGE', '/MT:8', '/XD', (Join-Path $root '.venv'), (Join-Path $root 'tmp'), '__pycache__', '/XF', '.usb-copy.lock', '*.pyc', '*-shm')
        if ($rc -ge 8) { throw "robocopy DeepTutor failed with exit code $rc" }
        & $python -B $verify confirm $backupRoot
        if ($LASTEXITCODE -eq 0) { break }
        if ($attempt -eq 2) { throw 'Concurrent changes during backup.' }
    }
    Write-Output "DeepTutor copy OK (robocopy exit code $rc)"
    if (-not $NoRestart) {
        Start-Process -FilePath $exe -ArgumentList @('start', '--home', ('"' + $root + '"'), '--detach', '--no-browser') -WindowStyle Hidden
    }

    # 4) Environment snapshot.
    foreach ($d in @("ScheduledTasks", "Firewall", "Env")) {
        New-Item -ItemType Directory -Force -Path (Join-Path $envRoot $d) | Out-Null
    }

    $etVersion = ((& "C:\Program Files\EasyTier\easytier-core.exe" --version 2>&1 | Out-String).Trim())
    if (-not $grouped) {
        $rc = Invoke-Robocopy "C:\Program Files\EasyTier" (Join-Path $envRoot "EasyTier\Program")
        if ($rc -ge 8) { throw "robocopy EasyTier failed with exit code $rc" }
        Copy-Item -LiteralPath "C:\ProgramData\EasyTier\config.toml" -Destination (Join-Path $envRoot "EasyTier\config.toml") -Force
        $serviceInfo = (& sc.exe qc easytier 2>&1 | Out-String)
        Set-Content -LiteralPath (Join-Path $envRoot "EasyTier\service-info.txt") -Encoding UTF8 -Value ($serviceInfo + "`r`nversion=" + $etVersion)
    }

    # Only the logon task starts the services. Older USB Startup files are manual launchers.
    # Scheduled tasks: export the two tasks that should be restored; save status of all three.
    foreach ($tn in @('DeepTutor HealthCheck', 'DeepTutor Weekly Memory')) {
        $xml = Export-ScheduledTask -TaskName $tn -ErrorAction SilentlyContinue
        if ($xml) { Set-Content -LiteralPath (Join-Path $envRoot ("ScheduledTasks\" + $tn + ".xml")) -Value $xml -Encoding Unicode }
    }
    $taskLines = foreach ($t in (Get-ScheduledTask -TaskName 'DeepTutor*' -ErrorAction SilentlyContinue)) {
        $ti = $t | Get-ScheduledTaskInfo
        "{0}|State={1}|Action={2}|NextRun={3}" -f $t.TaskName, $t.State, (($t.Actions | ForEach-Object { $_.Execute + ' ' + $_.Arguments }) -join ';'), $ti.NextRunTime
    }
    Set-Content -LiteralPath (Join-Path $envRoot "ScheduledTasks\tasks-summary.txt") -Value $taskLines -Encoding UTF8

    # Firewall rules related to DeepTutor / EasyTier / Magpie.
    $fwLines = Get-NetFirewallRule -ErrorAction SilentlyContinue | Where-Object { $_.DisplayName -match 'DeepTutor|EasyTier|Magpie' } | ForEach-Object {
        $p = $_ | Get-NetFirewallPortFilter
        $a = $_ | Get-NetFirewallAddressFilter
        $ap = $_ | Get-NetFirewallApplicationFilter
        "{0}|Enabled={1}|Direction={2}|Action={3}|Protocol={4}|LocalPort={5}|RemoteAddress={6}|Program={7}" -f $_.DisplayName, $_.Enabled, $_.Direction, $_.Action, $p.Protocol, ($p.LocalPort -join ','), ($a.RemoteAddress -join ','), $ap.Program
    }
    Set-Content -LiteralPath (Join-Path $envRoot "Firewall\rules.txt") -Value $fwLines -Encoding UTF8

    # Relevant environment variables (values are not printed to console).
    $envLines = @()
    foreach ($scope in @('User', 'Machine')) {
        $vars = [Environment]::GetEnvironmentVariables($scope)
        foreach ($k in ($vars.Keys | Sort-Object)) {
            if ($k -match '^(DEEPTUTOR.*|UV_.*|NODE.*|EASYTIER.*|PATH)$') {
                $envLines += "$scope|$k=$($vars[$k])"
            }
        }
    }
    Set-Content -LiteralPath (Join-Path $envRoot "Env\environment-relevant.txt") -Value $envLines -Encoding UTF8

    # Versions and the old PATH bridge.
    $vlines = @()
    $vlines += "backup_time=" + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')
    $vlines += "computer=" + $env:COMPUTERNAME
    $vlines += "user=" + $env:USERNAME
    $vlines += "os=" + [Environment]::OSVersion.VersionString
    $vlines += "powershell=" + $PSVersionTable.PSVersion.ToString()
    $vlines += "uv=" + ((& uv --version 2>&1 | Out-String).Trim())
    $vlines += "node=" + ((& node -v 2>&1 | Out-String).Trim())
    $vlines += "venv_python=" + ((& (Join-Path $root ".venv\Scripts\python.exe") --version 2>&1 | Out-String).Trim())
    $vlines += "easytier=" + $etVersion
    $mp = Join-Path $env:LOCALAPPDATA "Programs\magpie\magpie.exe"
    if (Test-Path -LiteralPath $mp) { $vlines += "magpie=" + (Get-Item -LiteralPath $mp).VersionInfo.ProductVersion }
    Set-Content -LiteralPath (Join-Path $envRoot "Env\versions.txt") -Value $vlines -Encoding UTF8
    $bridge = "C:\Users\31103\.local\bin\deeptutor.cmd"
    if (Test-Path -LiteralPath $bridge) { Copy-Item -LiteralPath $bridge -Destination (Join-Path $envRoot "Env\deeptutor.cmd") -Force }

    # Magpie program + core config (optional local LLM gateway). Skip chat transcripts/big backups.
    $magpieProg = Join-Path $env:LOCALAPPDATA "Programs\magpie"
    if (-not $grouped -and (Test-Path -LiteralPath $magpieProg)) {
        $rc = Invoke-Robocopy $magpieProg (Join-Path $envRoot "Magpie\Program") @("/R:1", "/W:1", "/MT:8")
        if ($rc -ge 8) { throw "Magpie program copy exit code $rc" }
    }
    $magpieCfg = Join-Path $env:USERPROFILE ".config\magpie"
    if (-not $grouped -and (Test-Path -LiteralPath $magpieCfg)) {
        $rc = Invoke-Robocopy $magpieCfg (Join-Path $envRoot "Magpie\config") @("/R:1", "/W:1", "/MT:8", "/XD", "gateway-conversations", "kept-calls", "auto-backups", "backups", "trash", "/XF", "usage.jsonl")
        if ($rc -ge 8) { throw "Magpie config copy exit code $rc" }
    }

    # Root README and backup metadata.
    $guide = Join-Path $root "docs\USB-RESTORE-GUIDE.md"
    if ($grouped) {
        $guideTitle = (Get-Content -LiteralPath $guide -Encoding UTF8 -TotalCount 1).TrimStart('#', ' ')
        $intro = @(
            '# DeepTutor',
            '',
            "[$guideTitle](DeepTutor/docs/USB-RESTORE-GUIDE.md)",
            '',
            '[BACKUP_INFO.txt](BACKUP_INFO.txt) | [SHA256.json](SHA256.json) | [files.json](../files.json)'
        )
        Set-Content -LiteralPath (Join-Path $backupRoot 'README.md') -Value $intro -Encoding UTF8
    } elseif (Test-Path -LiteralPath $guide) {
        Copy-Item -LiteralPath $guide -Destination (Join-Path $backupRoot "README.md") -Force
    }
    & $python -B $verify check $backupRoot
    if ($LASTEXITCODE -ne 0) { throw 'USB verification failed.' }
    $dstStats = Get-ChildItem -LiteralPath $dstProject -Recurse -File -Force | Measure-Object Length -Sum
    $info = @(
        "DeepTutor USB backup",
        ("backup_time=" + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')),
        "source=$root",
        "usb_root=$backupRoot",
        "project_copy=$dstProject",
        "project_files=$($dstStats.Count)",
        "verification=SHA256.json and SQLite quick_check passed",
        "project_size_mb=$([math]::Round($dstStats.Sum / 1MB, 1))",
        "venv=excluded (rebuild with: uv venv --python 3.12 .venv; uv pip install --python .venv\Scripts\python.exe -r requirements.lock)",
        "readme=$backupRoot\README.md",
        "Note: contains private study data, credentials, and the EasyTier network secret. Keep the USB drive safe."
    )
    if ($grouped) { $info += 'apps=../files.json (Magpie, DSH, Codex, EasyTier), SHA-256 passed' }
    Set-Content -LiteralPath (Join-Path $backupRoot "BACKUP_INFO.txt") -Value $info -Encoding UTF8
    Write-Output ("BACKUP OK: {0} files, {1:N1} MB -> {2}" -f $dstStats.Count, ($dstStats.Sum / 1MB), $backupRoot)
}
finally {
    $lockFile.Dispose()
    Remove-Item -LiteralPath $lock -ErrorAction SilentlyContinue
    if (-not $NoRestart) {
        Write-Output 'Checking the local services after backup...'
        & (Join-Path $PSScriptRoot 'healthcheck.ps1')
    }
}
