#Requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet('Inventory', 'Storage', 'Battery', 'Thermal')]
    [string]$Section,
    [switch]$Preview
)

$ErrorActionPreference = 'Stop'
$schemaVersion = 1
$kind = 'hardware'
$collectorVersion = '1.0'
$boundedMilliseconds = 8000
$Section = $Section.ToLowerInvariant()

$queries = switch ($Section) {
    'inventory' { @('Win32_VideoController (names, driver versions, status)') }
    'storage' { @('Get-PhysicalDisk', 'Get-PhysicalDisk | Get-StorageReliabilityCounter') }
    'battery' { @('Win32_Battery (charge, status, design and full charge capacity)') }
    'thermal' { @('root/wmi MSAcpi_ThermalZoneTemperature', 'nvidia-smi read-only query when installed') }
}

if ($Preview) {
    [ordered]@{
        schemaVersion = $schemaVersion
        kind = $kind
        section = $Section
        scope = 'This Windows PC. Read-only queries, no installs, no elevation, no file writes. JSON to standard output.'
        queries = $queries
        boundedProcessMilliseconds = $boundedMilliseconds
        availabilityStates = @('observed', 'unavailable', 'unsupported', 'permission_denied', 'error')
    } | ConvertTo-Json -Depth 5 -Compress
    return
}
if ([Environment]::OSVersion.Platform -ne 'Win32NT') { throw 'Run locally on the affected Windows PC.' }

$observations = New-Object System.Collections.ArrayList
$notes = New-Object System.Collections.ArrayList

function New-Observation {
    param(
        [string]$Id,
        [string]$Device,
        [string]$Sensor,
        [string]$Kind,
        [string]$Unit,
        $Value,
        [string]$Availability,
        [string]$Source,
        [string]$Note
    )
    $observation = [ordered]@{
        id = $Id
        device = $Device
        sensor = $Sensor
        kind = $Kind
        unit = $Unit
        value = $Value
        availability = $Availability
        source = $Source
    }
    if ($Note) { $observation['note'] = $Note }
    [void]$observations.Add($observation)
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
        try { $process.Kill() } catch { }
        return [ordered]@{ completed = $false; exitCode = $null; stdout = ''; stderr = '' }
    }
    return [ordered]@{ completed = $true; exitCode = $process.ExitCode; stdout = $stdout.Result; stderr = $stderr.Result }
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

if ($Section -eq 'inventory') {
    try {
        $adapters = @(Get-CimInstance -ClassName Win32_VideoController -ErrorAction Stop |
            Select-Object Name, DriverVersion, Status)
    } catch {
        $adapters = @()
        New-Observation -Id 'adapter-query' -Device 'system' -Sensor 'video controller' -Kind 'error' `
            -Unit 'state' -Value $null -Availability 'error' -Source 'Win32_VideoController'
    }
    $index = 0
    foreach ($adapter in $adapters) {
        $name = if ($adapter.Name) { [string]$adapter.Name } else { 'unknown adapter' }
        New-Observation -Id "adapter-$index" -Device "adapter-$index" -Sensor 'name' -Kind 'identity' `
            -Unit 'state' -Value $name -Availability 'observed' -Source 'Win32_VideoController'
        New-Observation -Id "adapter-$index-driver" -Device "adapter-$index" -Sensor 'driver version' -Kind 'identity' `
            -Unit 'state' -Value $(if ($adapter.DriverVersion) { [string]$adapter.DriverVersion } else { $null }) `
            -Availability $(if ($adapter.DriverVersion) { 'observed' } else { 'unavailable' }) -Source 'Win32_VideoController'
        $index++
    }
    if ($index -eq 0) {
        New-Observation -Id 'adapter-none' -Device 'system' -Sensor 'video controller' -Kind 'identity' `
            -Unit 'state' -Value $null -Availability 'unavailable' -Source 'Win32_VideoController'
    }
    [void]$notes.Add('Adapter names and driver versions only. No temperatures or clocks are read by the inventory section.')
}

if ($Section -eq 'storage') {
    $disks = @()
    try {
        $disks = @(Get-PhysicalDisk -ErrorAction Stop)
    } catch {
        New-Observation -Id 'storage-query' -Device 'system' -Sensor 'physical disk enumeration' -Kind 'error' `
            -Unit 'state' -Value $null -Availability 'error' -Source 'Get-PhysicalDisk'
    }
    if ($disks.Count -eq 0 -and $observations.Count -eq 0) {
        New-Observation -Id 'storage-none' -Device 'system' -Sensor 'physical disk enumeration' -Kind 'identity' `
            -Unit 'state' -Value $null -Availability 'unavailable' -Source 'Get-PhysicalDisk'
    }
    foreach ($disk in $disks) {
        $device = "disk-$($disk.DeviceId)"
        $fields = [ordered]@{
            model = @('identity', 'state', $disk.FriendlyName)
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

        $reliability = $null
        try {
            $reliability = $disk | Get-StorageReliabilityCounter -ErrorAction Stop
        } catch {
            $availability = 'error'
            if ($_.Exception.Message -match 'Access|denied|privilege|permission') {
                $availability = 'permission_denied'
            }
            New-Observation -Id "$device-reliability" -Device $device -Sensor 'reliability counters' -Kind 'availability' `
                -Unit 'state' -Value $null -Availability $availability -Source 'Get-StorageReliabilityCounter' `
                -Note 'Counters need an approved elevated session. Absence is not zero and not a health verdict.'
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
    [void]$notes.Add('Health and operational status are provider reports, not a media scan or a failure prediction.')
    [void]$notes.Add('Wear is the vendor endurance estimate. It is not a probability of failure.')
}

if ($Section -eq 'battery') {
    $batteries = @()
    try {
        $batteries = @(Get-CimInstance -ClassName Win32_Battery -ErrorAction Stop)
    } catch {
        New-Observation -Id 'battery-query' -Device 'system' -Sensor 'battery enumeration' -Kind 'error' `
            -Unit 'state' -Value $null -Availability 'error' -Source 'Win32_Battery'
    }
    if ($batteries.Count -eq 0) {
        New-Observation -Id 'battery-none' -Device 'system' -Sensor 'battery' -Kind 'identity' `
            -Unit 'state' -Value $null -Availability 'unavailable' -Source 'Win32_Battery' `
            -Note 'No battery is reported. On a desktop this is expected; capacity questions do not apply.'
    }
    $index = 0
    foreach ($battery in $batteries) {
        $device = "battery-$index"
        $fields = [ordered]@{
            chargeRemaining = @('state_of_charge', 'percent', $battery.EstimatedChargeRemaining)
            batteryStatus = @('charging_state', 'state', $battery.BatteryStatus)
            designCapacity = @('capacity', 'mWh', $battery.DesignCapacity)
            fullChargeCapacity = @('capacity', 'mWh', $battery.FullChargeCapacity)
            designVoltage = @('voltage', 'mV', $battery.DesignVoltage)
        }
        foreach ($name in $fields.Keys) {
            $definition = $fields[$name]
            $value = $definition[2]
            $available = $null -ne $value
            New-Observation -Id "$device-$name" -Device $device -Sensor $name -Kind $definition[0] `
                -Unit $definition[1] -Value $(if ($available) { $value } else { $null }) `
                -Availability $(if ($available) { 'observed' } else { 'unavailable' }) -Source 'Win32_Battery'
        }
        $index++
    }
    [void]$notes.Add('Capacity fields are firmware-reported and often absent. A missing value is unavailable, not zero.')
    [void]$notes.Add('A retained-capacity figure is an arithmetic estimate, not a safety certificate or a failure probability.')
}

if ($Section -eq 'thermal') {
    $zones = @()
    try {
        $zones = @(Get-CimInstance -Namespace 'root/wmi' -ClassName 'MSAcpi_ThermalZoneTemperature' -ErrorAction Stop)
    } catch {
        $availability = 'unavailable'
        if ($_.Exception.Message -match 'Access|denied|privilege|permission') { $availability = 'permission_denied' }
        New-Observation -Id 'zone-query' -Device 'system' -Sensor 'ACPI thermal zone' -Kind 'availability' `
            -Unit 'state' -Value $null -Availability $availability -Source 'MSAcpi_ThermalZoneTemperature' `
            -Note 'Firmware thermal zones are often absent and are not a CPU junction sensor when present.'
    }
    $zoneIndex = 0
    foreach ($zone in $zones) {
        $device = "zone-$zoneIndex"
        $raw = $zone.CurrentTemperature
        if ($null -ne $raw) {
            $celsius = [math]::Round(($raw / 10) - 273.15, 1)
            New-Observation -Id "$device-temperature" -Device $device -Sensor ([string]$zone.InstanceName) `
                -Kind 'firmware_zone' -Unit 'degC' -Value $celsius -Availability 'observed' `
                -Source 'MSAcpi_ThermalZoneTemperature' `
                -Note 'Converted from tenths of a kelvin as reported by the firmware zone. Not a CPU junction reading.'
        } else {
            New-Observation -Id "$device-temperature" -Device $device -Sensor ([string]$zone.InstanceName) `
                -Kind 'firmware_zone' -Unit 'degC' -Value $null -Availability 'unavailable' `
                -Source 'MSAcpi_ThermalZoneTemperature'
        }
        $zoneIndex++
    }

    $smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
    if ($null -eq $smi) {
        New-Observation -Id 'gpu-nvidia' -Device 'system' -Sensor 'NVIDIA GPU telemetry' -Kind 'availability' `
            -Unit 'state' -Value $null -Availability 'unsupported' -Source 'nvidia-smi' `
            -Note 'nvidia-smi is not installed. No GPU temperature is claimed.'
    } else {
        $capture = Invoke-BoundedCommand -Executable $smi.Source -TimeoutMilliseconds $boundedMilliseconds -Arguments @(
            '--query-gpu=timestamp,index,name,driver_version,temperature.gpu,temperature.memory,utilization.gpu,clocks.current.graphics,power.draw,power.limit',
            '--format=csv,noheader,nounits'
        )
        if (-not $capture.completed) {
            New-Observation -Id 'gpu-nvidia-timeout' -Device 'system' -Sensor 'NVIDIA GPU telemetry' -Kind 'availability' `
                -Unit 'state' -Value $null -Availability 'error' -Source 'nvidia-smi' `
                -Note 'The query did not complete within the bound and was stopped.'
        } elseif ($capture.exitCode -ne 0) {
            New-Observation -Id 'gpu-nvidia-error' -Device 'system' -Sensor 'NVIDIA GPU telemetry' -Kind 'availability' `
                -Unit 'state' -Value $null -Availability 'error' -Source 'nvidia-smi'
        } else {
            $columns = @(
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
            foreach ($line in ($capture.stdout -split "`r?`n")) {
                if ([string]::IsNullOrWhiteSpace($line)) { continue }
                $parts = @($line -split ',' | ForEach-Object { $_.Trim() })
                if ($parts.Count -lt $columns.Count) { continue }
                $gpu = "gpu-$($parts[1])"
                for ($i = 0; $i -lt $columns.Count; $i++) {
                    $definition = $columns[$i]
                    $raw = $parts[$i]
                    $isNa = $raw -eq 'N/A' -or $raw -eq '[N/A]' -or $raw -eq ''
                    $isText = $definition[2] -eq 'state'
                    $value = $null
                    if (-not $isNa) {
                        if ($isText) { $value = $raw }
                        else {
                            $parsed = 0.0
                            if ([double]::TryParse($raw, [ref]$parsed)) { $value = $parsed } else { $isNa = $true }
                        }
                    }
                    New-Observation -Id "$gpu-$($definition[0])" -Device $gpu -Sensor $definition[0] -Kind $definition[1] `
                        -Unit $definition[2] -Value $value `
                        -Availability $(if ($isNa) { 'unavailable' } else { 'observed' }) -Source 'nvidia-smi'
                }
            }
        }
    }
    [void]$notes.Add('No universal temperature threshold is applied here. Compare a reading with the exact model specification.')
    [void]$notes.Add('Fields the driver reports as N/A are unavailable, not zero.')
}

$observedCount = @($observations | Where-Object { $_.availability -eq 'observed' }).Count
$blockedCount = @($observations | Where-Object { $_.availability -eq 'permission_denied' -or $_.availability -eq 'error' }).Count
$status = 'unavailable'
if ($observedCount -gt 0) {
    if ($blockedCount -gt 0 -or $observations.Count -gt $observedCount) { $status = 'partial' } else { $status = 'observed' }
}

[ordered]@{
    schemaVersion = $schemaVersion
    kind = $kind
    section = $Section
    status = $status
    capturedAtUtc = [DateTime]::UtcNow.ToString('o')
    windowsBuild = [Environment]::OSVersion.Version.Build
    collectorVersion = $collectorVersion
    elevated = (Get-IsElevated)
    observations = @($observations)
    notes = @($notes)
} | ConvertTo-Json -Depth 8 -Compress
