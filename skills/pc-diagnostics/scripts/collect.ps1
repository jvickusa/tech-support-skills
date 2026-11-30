#Requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet('Inventory', 'Baseline', 'Symptom', 'Recovery')]
    [string]$Phase,
    [ValidateRange(2, 15)]
    [int]$Samples = 5,
    [switch]$IncludeProcessNames,
    [switch]$Preview,
    [switch]$CollectWorker
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'sampling.ps1')

$Phase = $Phase.ToLowerInvariant()
$deadlineMilliseconds = 45000
$intervalSeconds = 2
$processLimit = 1024
$counters = [ordered]@{
    processorTimePercent = '\Processor(_Total)\% Processor Time'
    availableMiB = '\Memory\Available MBytes'
    committedBytes = '\Memory\Committed Bytes'
    commitLimitBytes = '\Memory\Commit Limit'
    pagesInputPerSecond = '\Memory\Pages Input/sec'
    aggregatePhysicalDiskBytesPerSecond = '\PhysicalDisk(_Total)\Disk Bytes/sec'
}
if ($Phase -eq 'inventory' -and ($PSBoundParameters.ContainsKey('Samples') -or $IncludeProcessNames)) {
    throw 'Inventory accepts no sample or process-name options.'
}
if ($Preview) {
    $inventory = $Phase -eq 'inventory'
    [ordered]@{
        phase = $Phase
        scope = 'This Windows 11 PC. No network requests or file writes. JSON to standard output.'
        queries = $(if ($inventory) {
            'Get-CimInstance Win32_OperatingSystem', 'Get-CimInstance Win32_LogicalDisk'
        } else {
            'Get-CimInstance Win32_OperatingSystem', 'Get-Counter', 'Get-Process'
        })
        counters = $(if (-not $inventory) { $counters } else { $null })
        deadlineMilliseconds = $deadlineMilliseconds
        sampleCount = $(if (-not $inventory) { $Samples } else { $null })
        sampleIntervalSeconds = $(if (-not $inventory) { $intervalSeconds } else { $null })
        processRowsInspectedPerSample = $(if (-not $inventory) { $processLimit } else { $null })
        includeProcessNames = [bool]$IncludeProcessNames
    } | ConvertTo-Json -Depth 4 -Compress
    return
}
if ([Environment]::OSVersion.Platform -ne 'Win32NT') { throw 'Run locally on the affected Windows 11 PC.' }

if (-not $CollectWorker) {
    $maxRows = if ($Phase -eq 'inventory') { 1 } else { $Samples }
    $executable = if ($PSVersionTable.PSEdition -eq 'Desktop') { 'powershell.exe' } else { 'pwsh.exe' }
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = Join-Path $PSHOME $executable
    $start.Arguments = '-NoLogo -NoProfile -NonInteractive -File "{0}" -Phase {1} -CollectWorker' -f $PSCommandPath, $Phase
    if ($Phase -ne 'inventory') { $start.Arguments += " -Samples $Samples" }
    if ($IncludeProcessNames) { $start.Arguments += ' -IncludeProcessNames' }
    $start.UseShellExecute = $false
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $start.CreateNoWindow = $true
    $capture = Read-LocalCapture $start $deadlineMilliseconds $maxRows

    $status = 'observed'
    if ($capture.rows.Count -eq 0 -or @($capture.rows | Where-Object status -ne 'unavailable').Count -eq 0) {
        $status = 'unavailable'
    }
    elseif ($capture.rows.Count -lt $maxRows -or $capture.termination -ne 'completed' -or
        @($capture.rows | Where-Object status -ne 'observed').Count -gt 0) { $status = 'partial' }
    [ordered]@{
        schemaVersion = 1
        phase = $Phase
        status = $status
        termination = $capture.termination
        collectorWallMilliseconds = $capture.elapsedMilliseconds
        requestedRows = $maxRows
        rows = $capture.rows
    } | ConvertTo-Json -Depth 8 -Compress
    return
}

# Suppress native provider diagnostics, which may contain local identifiers.
try {
    $os = Get-CimInstance Win32_OperatingSystem -Property BuildNumber, ProductType, TotalVisibleMemorySize, SystemDrive -OperationTimeoutSec 5 -WarningAction SilentlyContinue
    if ($os.ProductType -ne 1 -or $os.BuildNumber -notmatch '\A\d{5}\z' -or [int]$os.BuildNumber -lt 22000) {
        exit 1
    }
    if ($Phase -eq 'inventory') {
        $disk = $null
        if ($os.SystemDrive -cmatch '\A[A-Za-z]:\z') {
            $filter = "DriveType=3 AND DeviceID='$($os.SystemDrive)'"
            $disk = Get-CimInstance Win32_LogicalDisk -Filter $filter -Property Size, FreeSpace -OperationTimeoutSec 5 -ErrorAction SilentlyContinue -WarningAction SilentlyContinue
        }
        [ordered]@{
            status = $(if ($null -eq $disk.Size -or $null -eq $disk.FreeSpace -or $null -eq $os.TotalVisibleMemorySize) {
                'partial'
            } else { 'observed' })
            capturedAtUtc = [DateTime]::UtcNow.ToString('o')
            windowsBuild = [int]$os.BuildNumber
            logicalProcessorsVisibleToCollector = [Environment]::ProcessorCount
            visiblePhysicalMemoryKiB = $os.TotalVisibleMemorySize
            systemVolumeBytes = $disk.Size
            systemVolumeFreeBytes = $disk.FreeSpace
        } | ConvertTo-Json -Compress
        return
    }

    $clock = [Diagnostics.Stopwatch]::StartNew()
    $state = @{ previous = $null }
    Get-Counter -Counter @($counters.Values) -SampleInterval $intervalSeconds -MaxSamples $Samples -ErrorAction SilentlyContinue -WarningAction SilentlyContinue |
        ForEach-Object {
            $sampleSet = $_
            $values = [ordered]@{}
            foreach ($key in $counters.Keys) { $values[$key] = $null }
            foreach ($sample in $sampleSet.CounterSamples) {
                $relativePath = $sample.Path -replace '^\\\\[^\\]+', ''
                foreach ($key in $counters.Keys) {
                    if ($relativePath -eq $counters[$key]) { $values[$key] = Get-CounterValue $sample }
                }
            }
            $snapshot = @{ elapsedMilliseconds = $clock.ElapsedMilliseconds; rows = @{}; attempted = 0; limited = $false }
            foreach ($process in (Get-Process -ErrorAction SilentlyContinue | Sort-Object Id | Select-Object -First ($processLimit + 1))) {
                if ($snapshot.attempted -eq $processLimit) {
                    $snapshot.limited = $true
                    break
                }
                $snapshot.attempted++
                try {
                    $entry = @{ id = $process.Id; started = $process.StartTime.ToUniversalTime().Ticks; cpuSeconds = $process.CPU }
                    $process.Refresh()
                    if ($process.HasExited -or $process.StartTime.ToUniversalTime().Ticks -ne $entry.started -or
                        $null -eq $entry.cpuSeconds) { continue }
                    if ($IncludeProcessNames) { $entry.name = $process.ProcessName }
                    $snapshot.rows[$entry.id] = $entry
                }
                catch { continue }
            }
            [ordered]@{
                status = $(if ($null -notin $values.Values) {
                    'observed'
                } elseif (@($values.Values | Where-Object { $null -ne $_ }).Count -gt 0) {
                    'partial'
                } else {
                    'unavailable'
                })
                capturedAtUtc = $sampleSet.Timestamp.ToUniversalTime().ToString('o')
                elapsedMilliseconds = $snapshot.elapsedMilliseconds
                counters = $values
                processWindow = Get-ProcessWindow $state.previous $snapshot -IncludeProcessNames:$IncludeProcessNames
            } | ConvertTo-Json -Depth 6 -Compress
            $state.previous = $snapshot
        }
}
catch {
    exit 1
}
