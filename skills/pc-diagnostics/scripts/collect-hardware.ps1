#Requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet('Inventory', 'Storage', 'Battery', 'Thermal')]
    [string]$Section,
    [switch]$Preview,
    [string]$DiskSerialNumber,
    [string]$DiskFriendlyName,
    [string]$Simulate,
    [Parameter(DontShow)]
    [ValidateRange(100, 15000)]
    [int]$SectionBudgetMilliseconds = 15000,
    [Parameter(DontShow)]
    [switch]$CollectWorker
)

$ErrorActionPreference = 'Stop'

# The worker streams rows to the parent that owns the section deadline. It is
# never the entry point, and the environment marker keeps it from being called
# by hand or reached by accident.
if ($CollectWorker -and $env:PC_DIAGNOSTICS_HARDWARE_CHILD -ne '1') {
    throw 'CollectWorker is internal. Run the public collector without this switch.'
}

$schemaVersion = 1
$kind = 'hardware'
$collectorVersion = '2.1'
$Section = $Section.ToLowerInvariant()

# Bounds. Every section is a snapshot inside these limits, never a monitor. The
# section budget is the overall deadline: the parent stops the worker when it
# expires and keeps the rows the worker already emitted.
$cimTimeoutSeconds = 5
$maxObservations = 256
$maxNotes = 12
$maxDisks = 16
$maxBatteries = 8
$maxZones = 16
$maxGpuDevices = 8
$maxTextLength = 120
$maxNoteLength = 240
$maxOutputBytes = 262144

$storageSelection = 'Detailed reliability counters are read only for one device confirmed by -DiskSerialNumber, -DiskFriendlyName, or both together. When both are given they must name the same device, and a unique device is confirmed only from a complete inventory. The provider DeviceId is not the Windows disk number.'
$queries = @(switch ($Section) {
    'inventory' { @('Win32_VideoController (names, driver versions, status)') }
    'storage' { @('Get-PhysicalDisk identity, bounded to 16 devices', 'Get-StorageReliabilityCounter for the one confirmed device only') }
    'battery' { @('Win32_Battery (charge, status, design and full charge capacity)') }
    'thermal' { @('root/wmi MSAcpi_ThermalZoneTemperature, bounded to 16 zones', 'nvidia-smi read-only query when installed') }
})

if ($Preview) {
    [ordered]@{
        schemaVersion = $schemaVersion
        kind = $kind
        section = $Section
        scope = 'This Windows PC. Read-only queries, no installs, no elevation, no file writes. JSON to standard output.'
        queries = $queries
        selection = $(if ($Section -eq 'storage') { $storageSelection } else { $null })
        bounds = [ordered]@{
            sectionBudgetMilliseconds = $SectionBudgetMilliseconds
            cimTimeoutSeconds = $cimTimeoutSeconds
            maxObservations = $maxObservations
            maxDisks = $maxDisks
            maxBatteries = $maxBatteries
            maxZones = $maxZones
            maxGpuDevices = $maxGpuDevices
            maxTextLength = $maxTextLength
        }
        availabilityStates = @('observed', 'unavailable', 'unsupported', 'permission_denied', 'error')
    } | ConvertTo-Json -Depth 6 -Compress
    return
}
if ([Environment]::OSVersion.Platform -ne 'Win32NT') { throw 'Run locally on the affected Windows PC.' }

$simulated = $null
if ($Simulate) {
    if (-not (Test-Path -LiteralPath $Simulate)) { throw "Simulation file not found: $Simulate" }
    $simulated = Get-Content -LiteralPath $Simulate -Raw | ConvertFrom-Json
}

# ------------------------------------------------------------------- helpers

$clock = [Diagnostics.Stopwatch]::StartNew()
$observations = New-Object System.Collections.ArrayList
$notes = New-Object System.Collections.ArrayList
$script:truncated = $false
$script:budgetReported = $false

function ConvertTo-SafeJson {
    # Keep the worker stream ASCII. An OEM name in one code page must not be
    # corrupted between the worker and the parent.
    param([object]$Value, [int]$Depth = 5)
    $json = $Value | ConvertTo-Json -Depth $Depth -Compress
    if ($null -eq $json) { return $null }
    return [regex]::Replace($json, '[^\x20-\x7E]', { param($match) '\u' + ('{0:x4}' -f [int][char]$match.Value) })
}

function Get-BoundedText {
    param([object]$Value, [int]$Limit = $maxTextLength)
    if ($null -eq $Value) { return $null }
    $text = [string]$Value
    $text = ($text -replace '[\x00-\x08\x0A-\x1F]', ' ')
    $text = $text.Trim()
    if ($text.Length -eq 0) { return $null }
    if ($text.Length -gt $Limit) { return $text.Substring(0, $Limit) }
    return $text
}

function Get-SimulatedSection {
    # A missing key is not an empty machine. It means the fixture supplied no
    # rows for that class, so nothing may be inferred from it.
    param([string]$Name)
    if ($null -eq $simulated) { return $null }
    $property = $simulated.PSObject.Properties[$Name]
    if ($null -eq $property -or $null -eq $property.Value) { return $null }
    return ,@($property.Value)
}

function New-Observation {
    param(
        [string]$Id,
        [string]$Device,
        [string]$Sensor,
        [string]$Kind,
        [string]$Unit,
        [object]$Value,
        [string]$Availability,
        [string]$Source,
        [string]$Note
    )
    if ($observations.Count -ge $maxObservations) {
        $script:truncated = $true
        return
    }
    $observation = [ordered]@{
        id = Get-BoundedText $Id 80
        device = Get-BoundedText $Device
        sensor = Get-BoundedText $Sensor
        kind = Get-BoundedText $Kind
        unit = Get-BoundedText $Unit 16
        value = if ($Value -is [string]) { Get-BoundedText $Value } else { $Value }
        availability = $Availability
        source = Get-BoundedText $Source
    }
    if ($Note) { $observation['note'] = Get-BoundedText $Note $maxNoteLength }
    [void]$observations.Add($observation)
    if ($CollectWorker) {
        Write-Output (ConvertTo-SafeJson ([ordered]@{ type = 'observation'; observation = $observation }) 5)
    }
}

function New-CollectorNote {
    param([string]$Text)
    $bounded = Get-BoundedText $Text $maxNoteLength
    if (-not $bounded) { return }
    if ($notes.Count -ge $maxNotes) { return }
    [void]$notes.Add($bounded)
    if ($CollectWorker) {
        Write-Output (ConvertTo-SafeJson ([ordered]@{ type = 'note'; text = $bounded }) 3)
    }
}

function Test-Budget {
    if ($clock.ElapsedMilliseconds -lt $SectionBudgetMilliseconds) { return $true }
    if (-not $script:budgetReported) {
        $script:budgetReported = $true
        New-Observation -Id 'section-budget' -Device 'system' -Sensor 'section budget' -Kind 'availability' `
            -Unit 'state' -Value $null -Availability 'error' -Source 'collect-hardware.ps1' `
            -Note "The section spent its $SectionBudgetMilliseconds ms budget. Later readings were not collected; earlier readings are preserved."
    }
    return $false
}

function Invoke-BoundedCommand {
    param([string]$Executable, [string[]]$Arguments, [int]$TimeoutMilliseconds)
    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName = $Executable
    $info.Arguments = ($Arguments -join ' ')
    $info.UseShellExecute = $false
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.CreateNoWindow = $true
    $process = New-Object Diagnostics.Process
    $process.StartInfo = $info
    [void]$process.Start()
    $stdout = $process.StandardOutput.ReadToEndAsync()
    $stderr = $process.StandardError.ReadToEndAsync()
    if (-not $process.WaitForExit($TimeoutMilliseconds)) {
        try { if (-not $process.HasExited) { $process.Kill() } } catch { }
        return [ordered]@{ completed = $false; exitCode = $null; stdout = ''; stderr = '' }
    }
    return [ordered]@{ completed = $true; exitCode = $process.ExitCode; stdout = $stdout.Result; stderr = $stderr.Result }
}

function New-BoundedCimSession {
    try {
        return New-CimSession -OperationTimeoutSec $cimTimeoutSeconds -ErrorAction Stop
    } catch {
        return $null
    }
}

function Get-IsElevated {
    try {
        $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
        $principal = New-Object Security.Principal.WindowsPrincipal($identity)
        return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    } catch {
        return $false
    }
}

function ConvertTo-InvariantNumber {
    param([string]$Text)
    $candidate = $Text.Trim()
    $parsed = 0.0
    if ([double]::TryParse($candidate, [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$parsed)) {
        return $parsed
    }
    if ($candidate -match '^[+-]?\d+,\d+$') {
        $candidate = $candidate.Replace(',', '.')
        if ([double]::TryParse($candidate, [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$parsed)) {
            return $parsed
        }
    }
    return $null
}

# ------------------------------------------------------- parent capture path

if (-not $CollectWorker) {
    . (Join-Path $PSScriptRoot 'sampling.ps1')
    $maxRows = $maxObservations + $maxNotes + 2
    $executable = if ($PSVersionTable.PSEdition -eq 'Desktop') { 'powershell.exe' } else { 'pwsh.exe' }
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = Join-Path $PSHOME $executable
    $arguments = '-NoLogo -NoProfile -NonInteractive -File "{0}" -Section {1} -CollectWorker -SectionBudgetMilliseconds {2}' -f
        $PSCommandPath, $Section, $SectionBudgetMilliseconds
    if ($Simulate) { $arguments += ' -Simulate "{0}"' -f $Simulate }
    if ($DiskSerialNumber) { $arguments += ' -DiskSerialNumber "{0}"' -f $DiskSerialNumber }
    if ($DiskFriendlyName) { $arguments += ' -DiskFriendlyName "{0}"' -f $DiskFriendlyName }
    $start.Arguments = $arguments
    $start.EnvironmentVariables['PC_DIAGNOSTICS_HARDWARE_CHILD'] = '1'
    $start.UseShellExecute = $false
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $start.CreateNoWindow = $true

    # The parent owns the deadline. It reads rows as they arrive, stops the
    # worker at the budget and keeps whatever the worker had already emitted.
    $capture = Read-LocalCapture $start $SectionBudgetMilliseconds $maxRows
    $rows = @($capture.rows)
    $collected = @($rows | Where-Object { $_.type -eq 'observation' } | ForEach-Object { $_.observation })
    $capturedNotes = @($rows | Where-Object { $_.type -eq 'note' } | ForEach-Object { [string]$_.text })
    $summary = @($rows | Where-Object { $_.type -eq 'summary' })[-1]

    $status = 'unavailable'
    if ($null -ne $summary -and $summary.status) { $status = [string]$summary.status }
    if ($capture.termination -eq 'timeout') { $status = 'timeout' }
    elseif ($capture.termination -eq 'output-limit') { $status = 'partial' }
    elseif ($capture.termination -ne 'completed' -and $collected.Count -eq 0) { $status = 'unavailable' }
    elseif ($capture.termination -ne 'completed') { $status = 'partial' }

    if ($capture.termination -eq 'timeout') {
        $capturedNotes += "The worker was stopped at the $SectionBudgetMilliseconds ms section deadline. Rows above were emitted before it; later readings were not collected, and provider work the worker had already started is not claimed to be cancelled."
    } elseif ($capture.termination -eq 'output-limit') {
        $capturedNotes += 'The worker reached the output bound and was stopped. Rows above were emitted before it.'
    } elseif ($capture.termination -ne 'completed') {
        $capturedNotes += 'The worker did not complete. Any rows it produced before it stopped are preserved above.'
    } elseif ($null -eq $summary) {
        $capturedNotes += 'The worker exited without a summary row, so no later reading is claimed.'
    }

    $document = [ordered]@{
        schemaVersion = $schemaVersion
        kind = $kind
        section = $Section
        status = $status
        evidenceSource = $(if ($Simulate) { 'synthetic' } else { 'collected' })
        capturedAtUtc = [DateTime]::UtcNow.ToString('o')
        windowsBuild = [Environment]::OSVersion.Version.Build
        collectorVersion = $collectorVersion
        elevated = (Get-IsElevated)
        termination = $capture.termination
        collectorWallMilliseconds = $capture.elapsedMilliseconds
        observations = $collected
        notes = @($capturedNotes)
    } | ConvertTo-Json -Depth 8 -Compress

    if ($document.Length -gt $maxOutputBytes) {
        $document = [ordered]@{
            schemaVersion = $schemaVersion
            kind = $kind
            section = $Section
            status = 'partial'
            evidenceSource = $(if ($Simulate) { 'synthetic' } else { 'collected' })
            capturedAtUtc = [DateTime]::UtcNow.ToString('o')
            windowsBuild = [Environment]::OSVersion.Version.Build
            collectorVersion = $collectorVersion
            elevated = (Get-IsElevated)
            termination = $capture.termination
            collectorWallMilliseconds = $capture.elapsedMilliseconds
            observations = @($collected | Select-Object -First 16)
            notes = @($capturedNotes) + 'Output was reduced to stay inside the maxOutputBytes bound.'
        } | ConvertTo-Json -Depth 8 -Compress
    }
    $document
    return
}

# ------------------------------------------------------------------ sections

if ($Section -eq 'inventory') {
    $adapters = @()
    if ($Simulate) {
        $simulatedAdapters = Get-SimulatedSection 'adapters'
        if ($null -eq $simulatedAdapters) {
            New-Observation -Id 'adapter-simulation' -Device 'system' -Sensor 'video controller' -Kind 'error' `
                -Unit 'state' -Value $null -Availability 'error' -Source 'Win32_VideoController' `
                -Note 'The simulation file supplied no adapters entry, so no adapter was read and none is inferred.'
        } else {
            $adapters = $simulatedAdapters
        }
    } else {
        $session = New-BoundedCimSession
        try {
            $arguments = @{ ClassName = 'Win32_VideoController'; ErrorAction = 'Stop'; OperationTimeoutSec = $cimTimeoutSeconds }
            if ($null -ne $session) { $arguments['CimSession'] = $session }
            $adapters = @(Get-CimInstance @arguments | Select-Object Name, DriverVersion, Status | Select-Object -First $maxGpuDevices)
        } catch {
            $availability = 'error'
            if ($_.Exception.Message -match 'Access|denied|privilege|permission') { $availability = 'permission_denied' }
            New-Observation -Id 'adapter-query' -Device 'system' -Sensor 'video controller' -Kind 'error' `
                -Unit 'state' -Value $null -Availability $availability -Source 'Win32_VideoController' `
                -Note 'The adapter query did not return. This is not a statement about the adapters.'
        } finally {
            if ($null -ne $session) { Remove-CimSession $session -ErrorAction SilentlyContinue }
        }
    }
    $index = 0
    foreach ($adapter in $adapters) {
        if (-not (Test-Budget)) { break }
        $name = if ($adapter.Name) { [string]$adapter.Name } else { 'unknown adapter' }
        New-Observation -Id "adapter-$index" -Device "adapter-$index" -Sensor 'name' -Kind 'identity' `
            -Unit 'state' -Value $name -Availability 'observed' -Source 'Win32_VideoController'
        New-Observation -Id "adapter-$index-driver" -Device "adapter-$index" -Sensor 'driver version' -Kind 'identity' `
            -Unit 'state' -Value $(if ($adapter.DriverVersion) { [string]$adapter.DriverVersion } else { $null }) `
            -Availability $(if ($adapter.DriverVersion) { 'observed' } else { 'unavailable' }) -Source 'Win32_VideoController'
        $index++
    }
    if ($index -eq 0 -and $observations.Count -eq 0) {
        New-Observation -Id 'adapter-none' -Device 'system' -Sensor 'video controller' -Kind 'identity' `
            -Unit 'state' -Value $null -Availability 'unavailable' -Source 'Win32_VideoController'
    }
    New-CollectorNote 'Adapter names and driver versions only. No temperatures or clocks are read by the inventory section.'
}

if ($Section -eq 'storage') {
    $disks = @()
    $enumerationFailed = $false
    $completeInventory = $true
    $session = $null
    if ($Simulate) {
        $simulatedDisks = Get-SimulatedSection 'disks'
        if ($null -eq $simulatedDisks) {
            $enumerationFailed = $true
            $completeInventory = $false
            New-Observation -Id 'storage-simulation' -Device 'system' -Sensor 'physical disk enumeration' -Kind 'error' `
                -Unit 'state' -Value $null -Availability 'error' -Source 'Get-PhysicalDisk' `
                -Note 'The simulation file supplied no disks entry, so nothing was queried and no disk is inferred.'
        } else {
            $disks = $simulatedDisks
        }
    } else {
        $session = New-BoundedCimSession
        if ($null -eq $session) {
            # Get-PhysicalDisk takes no per-call timeout, so it is not run without
            # a bounded session. An unbounded fallback query is not available.
            $enumerationFailed = $true
            $completeInventory = $false
            New-Observation -Id 'storage-session' -Device 'system' -Sensor 'physical disk enumeration' -Kind 'error' `
                -Unit 'state' -Value $null -Availability 'error' -Source 'Get-PhysicalDisk' `
                -Note 'The storage provider could not be reached inside a bounded session, so it was not queried.'
        } else {
            try {
                $disks = @(Get-PhysicalDisk -CimSession $session -ErrorAction Stop | Select-Object -First $maxDisks)
            } catch {
                $availability = 'error'
                if ($_.Exception.Message -match 'Access|denied|privilege|permission') { $availability = 'permission_denied' }
                $enumerationFailed = $true
                $completeInventory = $false
                New-Observation -Id 'storage-query' -Device 'system' -Sensor 'physical disk enumeration' -Kind 'error' `
                    -Unit 'state' -Value $null -Availability $availability -Source 'Get-PhysicalDisk' `
                    -Note 'The storage provider did not answer. Absence is not a health verdict.'
            }
        }
    }
    if ($disks.Count -eq 0 -and $observations.Count -eq 0) {
        New-Observation -Id 'storage-none' -Device 'system' -Sensor 'physical disk enumeration' -Kind 'identity' `
            -Unit 'state' -Value $null -Availability 'unavailable' -Source 'Get-PhysicalDisk'
    }
    # A truncated enumeration cannot establish that a selection is unique.
    if ($completeInventory -and $disks.Count -eq $maxDisks) { $completeInventory = $false }
    try {
        foreach ($disk in $disks) {
            if (-not (Test-Budget)) { break }
            $device = "disk-$($disk.DeviceId)"
            $fields = [ordered]@{
                model = @('identity', 'state', $disk.FriendlyName)
                serial = @('identity', 'state', $disk.SerialNumber)
                media = @('identity', 'state', $disk.MediaType)
                bus = @('identity', 'state', $disk.BusType)
                size = @('capacity', 'bytes', $disk.Size)
                health = @('provider_report', 'state', $disk.HealthStatus)
                operational = @('provider_report', 'state', [string]$disk.OperationalStatus)
                firmware = @('identity', 'state', $disk.FirmwareVersion)
            }
            foreach ($name in $fields.Keys) {
                $definition = $fields[$name]
                $value = $definition[2]
                $available = $null -ne $value -and "$value" -ne ''
                if ($value -is [System.Collections.IEnumerable] -and $value -isnot [string]) {
                    $value = ($value -join ',')
                    $available = $true
                }
                New-Observation -Id "$device-$name" -Device $device -Sensor $name -Kind $definition[0] `
                    -Unit $definition[1] -Value $(if ($available) { $value } else { $null }) `
                    -Availability $(if ($available) { 'observed' } else { 'unavailable' }) -Source 'Get-PhysicalDisk'
            }
        }

        $selection = $null
        $selectionProblem = $null
        $selectionNote = $null
        if ($DiskSerialNumber -or $DiskFriendlyName) {
            if ($enumerationFailed) {
                $selectionProblem = 'error'
                $selectionNote = 'The inventory did not complete, so the named device was not confirmed and its counters were not read.'
            } elseif (-not $completeInventory) {
                $selectionProblem = 'error'
                $selectionNote = "The inventory stopped at the $maxDisks device bound, so a unique device cannot be confirmed from it. Counters were not read."
            } else {
                $selectedMatches = @($disks | Where-Object {
                        $matched = $true
                        if ($DiskSerialNumber) { $matched = $matched -and "$($_.SerialNumber)" -eq $DiskSerialNumber }
                        if ($DiskFriendlyName) { $matched = $matched -and "$($_.FriendlyName)" -eq $DiskFriendlyName }
                        $matched
                    })
                if ($selectedMatches.Count -eq 1) {
                    $selection = $selectedMatches[0]
                } else {
                    $selectionProblem = 'error'
                    $selectionNote = $(if ($DiskSerialNumber -and $DiskFriendlyName) {
                            'The serial number and the friendly name do not identify one device together, so no counter was read.'
                        } else {
                            'The selection matched no device or more than one device, so counters were not queried.'
                        })
                }
            }
        }
        if ($null -eq $selection -and -not $selectionProblem) {
            New-Observation -Id 'reliability-selection' -Device 'system' -Sensor 'reliability counter selection' `
                -Kind 'availability' -Unit 'state' -Value $null -Availability 'unavailable' `
                -Source 'Get-StorageReliabilityCounter' `
                -Note 'Pass -DiskSerialNumber or -DiskFriendlyName to read detailed counters for one confirmed device. Counters were not queried for any disk.'
        } elseif ($selectionProblem) {
            New-Observation -Id 'reliability-selection' -Device 'system' -Sensor 'reliability counter selection' `
                -Kind 'availability' -Unit 'state' -Value $null -Availability 'error' `
                -Source 'Get-StorageReliabilityCounter' -Note $selectionNote
        } else {
            $device = "disk-$($selection.DeviceId)"
            $reliability = $null
            if ($Simulate) {
                if ($simulated.PSObject.Properties['reliability']) { $reliability = $simulated.reliability }
            } elseif (Test-Budget) {
                if ($null -eq $session) {
                    New-Observation -Id "$device-reliability" -Device $device -Sensor 'reliability counters' `
                        -Kind 'availability' -Unit 'state' -Value $null -Availability 'error' `
                        -Source 'Get-StorageReliabilityCounter' `
                        -Note 'The counter query takes no per-call timeout, so it was not run outside a bounded session.'
                } else {
                    try {
                        $reliability = $selection | Get-StorageReliabilityCounter -CimSession $session -ErrorAction Stop
                    } catch {
                        $availability = 'error'
                        if ($_.Exception.Message -match 'Access|denied|privilege|permission') { $availability = 'permission_denied' }
                        New-Observation -Id "$device-reliability" -Device $device -Sensor 'reliability counters' `
                            -Kind 'availability' -Unit 'state' -Value $null -Availability $availability `
                            -Source 'Get-StorageReliabilityCounter' `
                            -Note 'Counters need an approved elevated session and a responsive device. Absence is not zero and not a health verdict.'
                    }
                }
            }
            if ($null -ne $reliability) {
                $counters = [ordered]@{
                    wear = @('endurance', 'percent', $reliability.Wear)
                    temperature = @('temperature', 'degC', $reliability.Temperature)
                    readErrorsTotal = @('errors', 'count', $reliability.ReadErrorsTotal)
                    readErrorsUncorrected = @('errors', 'count', $reliability.ReadErrorsUncorrected)
                    writeErrorsTotal = @('errors', 'count', $reliability.WriteErrorsTotal)
                    writeErrorsUncorrected = @('errors', 'count', $reliability.WriteErrorsUncorrected)
                    powerOnHours = @('usage', 'hours', $reliability.PowerOnHours)
                    startStopCycles = @('usage', 'count', $reliability.StartStopCycleCount)
                    loadUnloadCycles = @('usage', 'count', $reliability.LoadUnloadCycleCount)
                }
                foreach ($name in $counters.Keys) {
                    $definition = $counters[$name]
                    $value = $definition[2]
                    $available = $null -ne $value
                    New-Observation -Id "$device-$name" -Device $device -Sensor $name -Kind $definition[0] `
                        -Unit $definition[1] -Value $(if ($available) { $value } else { $null }) `
                        -Availability $(if ($available) { 'observed' } else { 'unavailable' }) -Source 'Get-StorageReliabilityCounter'
                }
            }
        }
    } finally {
        if ($null -ne $session) { Remove-CimSession $session -ErrorAction SilentlyContinue }
    }
    if ($disks.Count -eq $maxDisks -and -not $Simulate) {
        New-CollectorNote "Device enumeration stopped at the $maxDisks device bound; additional disks were not listed."
    }
    New-CollectorNote 'Health and operational status are provider reports, not a media scan or a failure prediction.'
    New-CollectorNote 'Wear is the vendor endurance estimate. It is not a probability of failure.'
    New-CollectorNote 'The provider DeviceId is not the Windows disk number shown by Get-Disk.'
}

if ($Section -eq 'battery') {
    $batteries = @()
    if ($Simulate) {
        $simulatedBatteries = Get-SimulatedSection 'batteries'
        if ($null -eq $simulatedBatteries) {
            New-Observation -Id 'battery-simulation' -Device 'system' -Sensor 'battery enumeration' -Kind 'error' `
                -Unit 'state' -Value $null -Availability 'error' -Source 'Win32_Battery' `
                -Note 'The simulation file supplied no batteries entry, so no battery was read and none is inferred.'
        } else {
            $batteries = $simulatedBatteries
        }
    } else {
        $session = New-BoundedCimSession
        try {
            $arguments = @{ ClassName = 'Win32_Battery'; ErrorAction = 'Stop'; OperationTimeoutSec = $cimTimeoutSeconds }
            if ($null -ne $session) { $arguments['CimSession'] = $session }
            $batteries = @(Get-CimInstance @arguments | Select-Object -First $maxBatteries)
        } catch {
            $availability = 'error'
            if ($_.Exception.Message -match 'Access|denied|privilege|permission') { $availability = 'permission_denied' }
            New-Observation -Id 'battery-query' -Device 'system' -Sensor 'battery enumeration' -Kind 'error' `
                -Unit 'state' -Value $null -Availability $availability -Source 'Win32_Battery' `
                -Note 'The battery query did not answer. This does not mean the battery is absent or healthy.'
        } finally {
            if ($null -ne $session) { Remove-CimSession $session -ErrorAction SilentlyContinue }
        }
    }
    if ($batteries.Count -eq 0 -and $observations.Count -eq 0) {
        New-Observation -Id 'battery-none' -Device 'system' -Sensor 'battery' -Kind 'identity' `
            -Unit 'state' -Value $null -Availability 'unavailable' -Source 'Win32_Battery' `
            -Note 'No battery is reported. On a desktop this is expected; capacity questions do not apply.'
    }
    $index = 0
    foreach ($battery in $batteries) {
        if (-not (Test-Budget)) { break }
        $device = "battery-$index"
        $charge = $battery.EstimatedChargeRemaining
        New-Observation -Id "$device-chargeRemaining" -Device $device -Sensor 'chargeRemaining' -Kind 'state_of_charge' `
            -Unit 'percent' -Value $(if ($null -ne $charge) { $charge } else { $null }) `
            -Availability $(if ($null -ne $charge) { 'observed' } else { 'unavailable' }) -Source 'Win32_Battery'
        New-Observation -Id "$device-batteryStatus" -Device $device -Sensor 'batteryStatus' -Kind 'charging_state' `
            -Unit 'state' -Value $(if ($null -ne $battery.BatteryStatus) { $battery.BatteryStatus } else { $null }) `
            -Availability $(if ($null -ne $battery.BatteryStatus) { 'observed' } else { 'unavailable' }) -Source 'Win32_Battery'

        # Win32_Battery uses zero as an "unsupported" sentinel for the capacity fields.
        foreach ($definition in @(
                @('designCapacity', 'DesignCapacity'),
                @('fullChargeCapacity', 'FullChargeCapacity'))) {
            $name = $definition[0]
            $property = $battery.PSObject.Properties[$definition[1]]
            $value = if ($null -ne $property) { $property.Value } else { $null }
            if ($null -eq $value) {
                New-Observation -Id "$device-$name" -Device $device -Sensor $name -Kind 'capacity' `
                    -Unit 'mWh' -Value $null -Availability 'unavailable' -Source 'Win32_Battery' `
                    -Note 'The provider did not supply this capacity. It is unavailable, not zero.'
            } elseif ([double]$value -le 0) {
                New-Observation -Id "$device-$name" -Device $device -Sensor $name -Kind 'capacity' `
                    -Unit 'mWh' -Value $null -Availability 'unsupported' -Source 'Win32_Battery' `
                    -Note 'Win32_Battery reports zero here as a sentinel for an unsupported value. No capacity figure is claimed.'
            } else {
                New-Observation -Id "$device-$name" -Device $device -Sensor $name -Kind 'capacity' `
                    -Unit 'mWh' -Value $value -Availability 'observed' -Source 'Win32_Battery' `
                    -Note 'Firmware estimate for a full pack. This is not the charge remaining.'
            }
        }

        $voltage = $battery.DesignVoltage
        New-Observation -Id "$device-designVoltage" -Device $device -Sensor 'designVoltage' -Kind 'voltage' `
            -Unit 'mV' -Value $(if ($null -ne $voltage) { $voltage } else { $null }) `
            -Availability $(if ($null -ne $voltage) { 'observed' } else { 'unavailable' }) -Source 'Win32_Battery'
        $index++
    }
    if ($batteries.Count -eq $maxBatteries) {
        New-CollectorNote "Battery enumeration stopped at the $maxBatteries battery bound."
    }
    New-CollectorNote 'Capacity fields are firmware-reported and often absent. A missing value is unavailable, not zero.'
    New-CollectorNote 'A retained-capacity figure is an arithmetic estimate, not a safety certificate or a failure probability.'
}

if ($Section -eq 'thermal') {
    $zones = @()
    $zonesAnswered = $false
    if ($Simulate) {
        $simulatedZones = Get-SimulatedSection 'zones'
        if ($null -eq $simulatedZones) {
            New-Observation -Id 'zone-simulation' -Device 'system' -Sensor 'ACPI thermal zone' -Kind 'error' `
                -Unit 'state' -Value $null -Availability 'error' -Source 'MSAcpi_ThermalZoneTemperature' `
                -Note 'The simulation file supplied no zones entry, so no zone was read and none is inferred.'
        } else {
            $zones = $simulatedZones
            $zonesAnswered = $true
        }
    } else {
        $session = New-BoundedCimSession
        try {
            $arguments = @{
                Namespace = 'root/wmi'; ClassName = 'MSAcpi_ThermalZoneTemperature'
                ErrorAction = 'Stop'; OperationTimeoutSec = $cimTimeoutSeconds
            }
            if ($null -ne $session) { $arguments['CimSession'] = $session }
            $zones = @(Get-CimInstance @arguments | Select-Object -First $maxZones)
            $zonesAnswered = $true
        } catch {
            $availability = 'unavailable'
            if ($_.Exception.Message -match 'Access|denied|privilege|permission') { $availability = 'permission_denied' }
            New-Observation -Id 'zone-query' -Device 'system' -Sensor 'ACPI thermal zone' -Kind 'availability' `
                -Unit 'state' -Value $null -Availability $availability -Source 'MSAcpi_ThermalZoneTemperature' `
                -Note 'Firmware thermal zones are often absent and are not a CPU junction sensor when present.'
        } finally {
            if ($null -ne $session) { Remove-CimSession $session -ErrorAction SilentlyContinue }
        }
    }
    if ($zonesAnswered -and $zones.Count -eq 0) {
        New-Observation -Id 'zone-none' -Device 'system' -Sensor 'ACPI thermal zone' -Kind 'availability' `
            -Unit 'state' -Value $null -Availability 'unavailable' -Source 'MSAcpi_ThermalZoneTemperature' `
            -Note 'The query completed and reported no firmware thermal zone. That is not zero degrees.'
    }
    $zoneIndex = 0
    foreach ($zone in $zones) {
        if (-not (Test-Budget)) { break }
        $device = "zone-$zoneIndex"
        $raw = $zone.CurrentTemperature
        if ($null -ne $raw -and [double]$raw -gt 0) {
            $celsius = [math]::Round(([double]$raw / 10) - 273.15, 1)
            New-Observation -Id "$device-temperature" -Device $device -Sensor ([string]$zone.InstanceName) `
                -Kind 'firmware_zone' -Unit 'degC' -Value $celsius -Availability 'observed' `
                -Source 'MSAcpi_ThermalZoneTemperature' `
                -Note 'Converted from tenths of a kelvin as reported by a firmware zone. Not a CPU junction reading.'
        } else {
            New-Observation -Id "$device-temperature" -Device $device -Sensor ([string]$zone.InstanceName) `
                -Kind 'firmware_zone' -Unit 'degC' -Value $null -Availability 'unavailable' `
                -Source 'MSAcpi_ThermalZoneTemperature' `
                -Note 'The firmware zone reported no usable temperature. This is not zero degrees.'
        }
        $zoneIndex++
    }

    $gpuColumns = @(
        @('timestamp', 'time', 'state'),
        @('index', 'identity', 'state'),
        @('name', 'identity', 'state'),
        @('driverVersion', 'identity', 'state'),
        @('temperature', 'edge_temperature', 'degC'),
        @('memoryTemperature', 'memory_temperature', 'degC'),
        @('utilization', 'utilization', 'percent'),
        @('graphicsClock', 'clock', 'MHz'),
        @('powerDraw', 'power', 'W'),
        @('powerLimit', 'power_limit', 'W')
    )
    $gpuSeen = 0
    $gpuLines = $null
    if ($Simulate) {
        # A fixture may describe GPU rows. It may never cause a native query.
        $simulatedLines = Get-SimulatedSection 'gpuLines'
        if ($null -eq $simulatedLines) {
            New-Observation -Id 'gpu-simulation' -Device 'system' -Sensor 'NVIDIA GPU telemetry' -Kind 'availability' `
                -Unit 'state' -Value $null -Availability 'error' -Source 'nvidia-smi' `
                -Note 'The simulation file supplied no gpuLines entry. No executable was run and no GPU field is claimed.'
        } elseif ($simulatedLines.Count -eq 0) {
            New-Observation -Id 'gpu-empty' -Device 'system' -Sensor 'NVIDIA GPU telemetry' -Kind 'availability' `
                -Unit 'state' -Value $null -Availability 'unavailable' -Source 'nvidia-smi' `
                -Note 'The recorded query completed and returned no rows, so no GPU temperature is claimed.'
        } else {
            New-CollectorNote 'GPU rows were replayed from the simulation file through the same parsing path. No executable was run and no driver was queried.'
            $gpuLines = $simulatedLines
        }
    } elseif (-not (Test-Budget)) {
        New-Observation -Id 'gpu-nvidia-budget' -Device 'system' -Sensor 'NVIDIA GPU telemetry' -Kind 'availability' `
            -Unit 'state' -Value $null -Availability 'error' -Source 'nvidia-smi' `
            -Note 'The section budget was spent before the GPU query, so no GPU reading was taken.'
    } else {
        $smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
        if ($null -eq $smi) {
            New-Observation -Id 'gpu-nvidia' -Device 'system' -Sensor 'NVIDIA GPU telemetry' -Kind 'availability' `
                -Unit 'state' -Value $null -Availability 'unsupported' -Source 'nvidia-smi' `
                -Note 'nvidia-smi is not installed. No GPU temperature is claimed.'
        } else {
            $remaining = [math]::Max(1000, $SectionBudgetMilliseconds - $clock.ElapsedMilliseconds)
            $capture = Invoke-BoundedCommand -Executable $smi.Source -TimeoutMilliseconds ([int]$remaining) -Arguments @(
                '--query-gpu=timestamp,index,name,driver_version,temperature.gpu,temperature.memory,utilization.gpu,clocks.current.graphics,power.draw,power.limit',
                '--format=csv,noheader,nounits'
            )
            if (-not $capture.completed) {
                New-Observation -Id 'gpu-nvidia-timeout' -Device 'system' -Sensor 'NVIDIA GPU telemetry' -Kind 'availability' `
                    -Unit 'state' -Value $null -Availability 'error' -Source 'nvidia-smi' `
                    -Note 'The query did not complete within the bound and was stopped.'
            } elseif ($capture.exitCode -ne 0) {
                New-Observation -Id 'gpu-nvidia-error' -Device 'system' -Sensor 'NVIDIA GPU telemetry' -Kind 'availability' `
                    -Unit 'state' -Value $null -Availability 'error' -Source 'nvidia-smi' `
                    -Note 'nvidia-smi returned a non-zero exit status, so no field from it is treated as a reading.'
            } else {
                $gpuLines = @($capture.stdout -split "`r?`n" | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
                if ($gpuLines.Count -eq 0) {
                    $gpuLines = $null
                    New-Observation -Id 'gpu-empty' -Device 'system' -Sensor 'NVIDIA GPU telemetry' -Kind 'availability' `
                        -Unit 'state' -Value $null -Availability 'unavailable' -Source 'nvidia-smi' `
                        -Note 'The query completed and returned no rows, so no GPU temperature is claimed.'
                }
            }
        }
    }
    if ($null -ne $gpuLines) {
        foreach ($line in $gpuLines) {
            if (-not (Test-Budget)) { break }
            if ($gpuSeen -ge $maxGpuDevices) {
                New-CollectorNote "GPU output stopped at the $maxGpuDevices device bound."
                break
            }
            $parts = @($line -split ',' | ForEach-Object { $_.Trim() })
            if ($parts.Count -ne $gpuColumns.Count) {
                New-Observation -Id "gpu-malformed-$gpuSeen" -Device "gpu-$gpuSeen" -Sensor 'row' -Kind 'availability' `
                    -Unit 'state' -Value $null -Availability 'error' -Source 'nvidia-smi' `
                    -Note 'The row did not have the expected column count and was not parsed.'
                continue
            }
            $indexText = $parts[1]
            $indexValue = ConvertTo-InvariantNumber $indexText
            $gpu = if ($null -ne $indexValue) { "gpu-$([int]$indexValue)" } else { "gpu-row-$gpuSeen" }
            for ($i = 0; $i -lt $gpuColumns.Count; $i++) {
                $definition = $gpuColumns[$i]
                $raw = $parts[$i]
                $isNa = $raw -eq 'N/A' -or $raw -eq '[N/A]' -or $raw -eq '[Not Supported]' -or $raw -eq ''
                $isText = $definition[2] -eq 'state'
                $value = $null
                if (-not $isNa) {
                    if ($isText) { $value = $raw }
                    else {
                        $value = ConvertTo-InvariantNumber $raw
                        if ($null -eq $value) { $isNa = $true }
                    }
                }
                New-Observation -Id "$gpu-$($definition[0])" -Device $gpu -Sensor $definition[0] -Kind $definition[1] `
                    -Unit $definition[2] -Value $value `
                    -Availability $(if ($isNa) { 'unavailable' } else { 'observed' }) -Source 'nvidia-smi' `
                    -Note $(if ($isNa) { 'The driver reported this field as unavailable for this device. It is not zero.' } else { $null })
            }
            $gpuSeen++
        }
    }
    New-CollectorNote 'No universal temperature threshold is applied here. Compare a reading with the exact model specification.'
    New-CollectorNote 'Fields the driver reports as N/A are unavailable, not zero.'
    New-CollectorNote 'An ACPI firmware zone is not a CPU junction temperature.'
}

$observedCount = @($observations | Where-Object { $_.availability -eq 'observed' }).Count
$blockedCount = @($observations | Where-Object { $_.availability -eq 'permission_denied' -or $_.availability -eq 'error' }).Count
$status = 'unavailable'
if ($observedCount -gt 0) {
    if ($blockedCount -gt 0 -or $observations.Count -gt $observedCount -or $script:truncated) { $status = 'partial' } else { $status = 'observed' }
}
if ($script:budgetReported) { $status = 'partial' }
if ($script:truncated) {
    New-CollectorNote "Observation output stopped at the $maxObservations observation bound; later readings were dropped."
}

if ($CollectWorker) {
    Write-Output (ConvertTo-SafeJson ([ordered]@{
                type = 'summary'
                status = $status
                truncated = $script:truncated
                observations = $observations.Count
            }) 3)
}
