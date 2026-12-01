param([string]$DriveLetter)

$ErrorActionPreference = 'Stop'
$metric = 'windows-storage-size-remaining'

function Get-SelectedVolume([char]$Letter) {
    $partition = @(Get-Partition -DriveLetter $Letter -ErrorAction Stop)
    if ($partition.Count -ne 1 -or $partition[0].DriveLetter -ne $Letter) {
        throw 'unsupported_partition'
    }
    $volume = @(Get-Volume -Partition $partition[0] -ErrorAction Stop)
    if ($volume.Count -ne 1 -or $volume[0].DriveLetter -ne $Letter -or
        $volume[0].DriveType -ne 'Fixed' -or $volume[0].Path -notmatch
        '^\\\\\?\\Volume\{[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\}\\$' -or
        $volume[0].FileSystem -notin @('NTFS', 'ReFS', 'FAT32', 'exFAT') -or
        $partition[0].AccessPaths -notcontains "$($Letter):\" -or
        $partition[0].AccessPaths -notcontains $volume[0].Path) {
        throw 'unsupported_volume'
    }
    $volume[0]
}

try {
    if ($env:OS -ne 'Windows_NT' -or $DriveLetter -notmatch '\A[A-Za-z]\z') {
        throw 'expected_local_drive_letter'
    }
    $letter = [char]$DriveLetter.ToUpperInvariant()
    $root = "$($letter):\"
    if ([System.IO.DriveInfo]::new($root).DriveType -ne [System.IO.DriveType]::Fixed) {
        throw 'expected_fixed_drive'
    }
    $volume = Get-SelectedVolume $letter
    $observed = [DateTime]::UtcNow.ToString("yyyy-MM-ddTHH:mm:ss.ffffff'Z'",
        [Globalization.CultureInfo]::InvariantCulture)
    $confirmed = Get-SelectedVolume $letter
    if ($confirmed.Path -ne $volume.Path -or $confirmed.FileSystem -ne $volume.FileSystem -or
        $confirmed.Size -ne $volume.Size -or $null -eq $volume.SizeRemaining -or
        $volume.Size -le 0 -or $volume.SizeRemaining -gt $volume.Size) {
        throw 'identity_or_counters_unavailable'
    }
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $identity = "$($volume.Path.ToLowerInvariant())|$($volume.FileSystem.ToLowerInvariant())"
        $hash = $sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($identity))
        $id = [BitConverter]::ToString($hash).Replace('-', '').ToLowerInvariant()
    }
    finally {
        $sha.Dispose()
    }
    [ordered]@{
        platform = 'windows'
        source = 'windows-storage'
        observed_at = $observed
        volume_id = $id
        scope_id = 'whole-volume'
        metric = $metric
        capacity = ([uint64]$volume.Size).ToString([Globalization.CultureInfo]::InvariantCulture)
        free = ([uint64]$volume.SizeRemaining).ToString([Globalization.CultureInfo]::InvariantCulture)
        limitations = @('storage_provider_counters', 'non_atomic_reading', 'no_caller_quota_measurement')
    } | ConvertTo-Json -Compress
    exit 0
}
catch {
    [ordered]@{ status = 'unavailable'; reason = 'fixed_partition_volume_or_counters_unavailable' } |
        ConvertTo-Json -Compress
    exit 2
}
