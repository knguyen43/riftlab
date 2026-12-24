# Finish the previously verified copy without changing model/source provenance.
$ErrorActionPreference = 'Stop'
$taskRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$taskExpectedRoot = 'C:\Users\Khang\Documents\ChatGPT\riftlab'
if ($taskRoot -ne $taskExpectedRoot) { throw 'This migration is scoped to the verified Rift Lab workspace.' }
$taskSource = Join-Path $taskRoot 'runs'
$taskBackup = Join-Path $taskRoot 'runs.internal-backup'
$taskDestination = 'D:\RiftLab\runs'
$taskReportPath = Join-Path $taskRoot 'research\storage-transfer-verification-after-repair.json'
$taskReport = Get-Content -LiteralPath $taskReportPath -Raw | ConvertFrom-Json
if ($taskReport.status -ne 'passed' -or $taskReport.source -ne $taskSource -or $taskReport.destination -ne $taskDestination) {
    throw 'A matching successful copy verification is required.'
}
if (([DateTimeOffset]::UtcNow - [DateTimeOffset]::Parse($taskReport.at)).TotalMinutes -gt 10) {
    throw 'Copy verification is stale. Reverify before switching storage.'
}
$taskVolume = Get-Volume -DriveLetter D
if ($taskVolume.HealthStatus -ne 'Healthy' -or @($taskVolume.OperationalStatus) -notcontains 'OK') {
    throw 'The external volume must report Healthy / OK.'
}
$taskTrainers = @(Get-CimInstance Win32_Process | Where-Object {
    $_.Name -match '^python(w)?\.exe$' -and $_.CommandLine -match 'scripts[\\/](train_farm|train_headless|continue_training)\.py'
})
if ($taskTrainers.Count) { throw 'Stop training before changing storage.' }
if (Test-Path -LiteralPath $taskBackup) { throw 'The internal backup path already exists; inspect it first.' }
$taskSourceItem = Get-Item -LiteralPath $taskSource
if ($taskSourceItem.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'The source is already a link; inspect it first.' }
if (-not (Test-Path -LiteralPath $taskDestination -PathType Container)) { throw 'External copy is missing.' }
foreach ($taskPath in @($taskSource, $taskBackup)) {
    $taskAbsolute = [IO.Path]::GetFullPath($taskPath)
    if (-not $taskAbsolute.StartsWith($taskRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Internal move/delete target escaped the workspace.'
    }
}
$taskFreeBefore = (Get-Volume -DriveLetter C).SizeRemaining

# Same-volume rename retains every original as a backup. No originals are deleted.
Move-Item -LiteralPath $taskSource -Destination $taskBackup
try {
    New-Item -ItemType Junction -Path $taskSource -Target $taskDestination | Out-Null
} catch {
    if (-not (Test-Path -LiteralPath $taskSource)) {
        Move-Item -LiteralPath $taskBackup -Destination $taskSource
    }
    throw
}
$taskLink = Get-Item -LiteralPath $taskSource
if ($taskLink.LinkType -ne 'Junction' -or @($taskLink.Target) -notcontains $taskDestination) {
    throw 'The storage link is incorrect. Internal rollback data has been retained.'
}

# Verify path resolution, atomic future writes and checkpoint provenance through the original path.
$taskProbeScript = @'
from pathlib import Path
import json,sys
from riftbound_zero import game
from riftbound_zero.network import load_checkpoint
from riftlab_farm.provenance import provenance_for
from scripts.farm_io import atomic_json
root=Path.cwd(); logical=root/'runs'; external=Path('D:/RiftLab/runs').resolve()
assert logical.resolve()==external, (logical.resolve(),external)
run=logical/'irelia-farm-006'
cfg=json.loads((run/'config.json').read_text())
expected=provenance_for(game,cfg['provenance']['game_config'])
assert expected==cfg['provenance']
summary=json.loads((run/'summary.json').read_text())
_,payload=load_checkpoint(run/summary['latest_checkpoint'],provenance=expected)
assert payload['iteration']==28 and payload['optimizer']['state']
probe=logical/'.storage-write-probe.json'
assert not probe.exists()
try:
    atomic_json(probe,{'version':1})
    atomic_json(probe,{'version':2})
    assert json.loads((external/probe.name).read_text())=={'version':2}
finally:
    if probe.exists(): probe.unlink()
print('Original run path resolves to D:; atomic writes and checkpoint 28 provenance pass.')
'@
Push-Location -LiteralPath $taskRoot
try {
    $taskProbeScript | & 'C:\Python310\python.exe' -
    if ($LASTEXITCODE -ne 0) { throw 'Active-path checks failed. Internal backup retained.' }
} finally { Pop-Location }

# Confirm that the retained C: backup still contains the verified original files.
$taskBackupItem = Get-Item -LiteralPath $taskBackup
if ($taskBackupItem.FullName -ne (Join-Path $taskExpectedRoot 'runs.internal-backup') -or
    ($taskBackupItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw 'Unexpected internal backup path.'
}
$taskBackupEntries = @(Get-ChildItem -LiteralPath $taskBackup -Force -Recurse)
if (@($taskBackupEntries | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }).Count) {
    throw 'An internal reparse point was found; backup retained.'
}
$taskBackupFiles = @($taskBackupEntries | Where-Object { -not $_.PSIsContainer })
if ($taskBackupFiles.Count -ne $taskReport.file_count) { throw 'Internal file inventory changed; backup retained.' }
$taskChecked = 0
foreach ($taskFile in $taskReport.files.PSObject.Properties) {
    $taskPath = [IO.Path]::GetFullPath((Join-Path $taskBackup $taskFile.Name))
    if (-not $taskPath.StartsWith($taskBackup + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Verification path escaped the internal backup.'
    }
    $taskInfo = Get-Item -LiteralPath $taskPath
    if ($taskInfo.Length -ne $taskFile.Value.bytes -or
        (Get-FileHash -LiteralPath $taskPath -Algorithm SHA256).Hash.ToLowerInvariant() -ne $taskFile.Value.sha256) {
        throw "Internal original changed after verification: $($taskFile.Name). Backup retained."
    }
    $taskChecked++
}
"Verified $taskChecked original file hashes; every original remains in the internal backup."

$taskTransferPath = Join-Path $taskRoot 'research\storage-transfer.json'
$taskTransferObject = Get-Content -LiteralPath $taskTransferPath -Raw | ConvertFrom-Json
$taskTransfer = @{}
foreach ($taskProperty in $taskTransferObject.PSObject.Properties) { $taskTransfer[$taskProperty.Name] = $taskProperty.Value }
$taskTransfer['status'] = 'external_storage_active_originals_retained'
$taskTransfer['completed_at'] = [DateTimeOffset]::UtcNow.ToString('o')
$taskTransfer['source_retained'] = $true
$taskTransfer['internal_backup_path'] = $taskBackup
$taskTransfer['internal_cleanup'] = 'Pending explicit user approval; no originals deleted'
$taskTransfer['active_storage_switched'] = $true
$taskTransfer['active_storage'] = $taskDestination
$taskTransfer['logical_run_directory'] = $taskSource
$taskTransfer['link_type'] = 'Junction'
$taskTransfer['volume_health'] = 'Healthy / OK; dirty flag cleared before migration'
$taskTransfer['previous_volume_warning'] = $taskTransfer['volume_warning']
$taskTransfer['volume_warning'] = $null
$taskTransfer['next_step'] = 'Normal local/remote launch commands resume from the external drive. Keep D: connected. Removing the retained C: backup requires explicit user approval.'
$taskTransfer['internal_free_bytes_before'] = $taskFreeBefore
$taskTransfer['internal_free_bytes_after'] = (Get-Volume -DriveLetter C).SizeRemaining
$taskTransfer['verification_report'] = 'research/storage-transfer-verification-after-repair.json'
$taskTransfer['verification_report_sha256'] = (Get-FileHash -LiteralPath $taskReportPath -Algorithm SHA256).Hash.ToLowerInvariant()
[IO.File]::WriteAllText($taskTransferPath, ($taskTransfer | ConvertTo-Json -Depth 6), [Text.UTF8Encoding]::new($false))
[PSCustomObject]@{
    Status='external_storage_active'; LogicalPath=$taskSource; ActualStorage=$taskDestination
    VerifiedFiles=$taskChecked; Checkpoint=28
    OriginalsKeptAt=$taskBackup
} | ConvertTo-Json
