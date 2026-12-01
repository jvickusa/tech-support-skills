#Requires -Version 5.1
$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot '..\skills\pc-diagnostics\scripts\collect-hardware.ps1'
$normalizer = Join-Path $PSScriptRoot '..\skills\pc-diagnostics\scripts\hardware_evidence.py'
$simulation = Join-Path $PSScriptRoot 'fixtures\collector-simulation.json'
$failures = New-Object System.Collections.ArrayList

function Assert-True {
    param([bool]$Condition, [string]$Message)
    if (-not $Condition) { [void]$failures.Add($Message) }
}

function Invoke-Collector {
    param([string[]]$Arguments)
    $raw = & powershell.exe -NoLogo -NoProfile -NonInteractive -File $script @Arguments 2>$null
    $document = $null
    try { $document = ($raw | Out-String) | ConvertFrom-Json } catch { }
    return $document
}

function Get-Observation {
    param($Document, [string]$Id)
    $found = @($Document.observations | Where-Object { $_.id -eq $Id })
    # Emit the array itself so a single match is still indexable by the caller.
    Write-Output -NoEnumerate $found
}

Assert-True (Test-Path -LiteralPath $script) 'collector script is missing'
Assert-True (Test-Path -LiteralPath $simulation) 'collector simulation fixture is missing'

$bytes = [IO.File]::ReadAllBytes((Resolve-Path -LiteralPath $script).Path)
$nonAscii = @($bytes | Where-Object { $_ -gt 127 })
Assert-True ($nonAscii.Count -eq 0) "collector must stay ASCII for Windows PowerShell 5.1, found $($nonAscii.Count) bytes"

$text = [IO.File]::ReadAllText((Resolve-Path -LiteralPath $script).Path)
Assert-True ($text -notmatch 'Start-Process.*-Verb\s+RunAs') 'collector must not elevate'
Assert-True ($text -notmatch 'Set-ItemProperty|Remove-Item|New-Item|Out-File') 'collector must not write or change state'
Assert-True ($text -match 'OperationTimeoutSec') 'collector must bound CIM calls with an operation timeout'
Assert-True ($text -match 'maxObservations') 'collector must cap observation count'

# --- preview: non-collecting, bounded, and selection-aware -------------------

foreach ($section in @('Inventory', 'Storage', 'Battery', 'Thermal')) {
    $document = Invoke-Collector -Arguments @('-Section', $section, '-Preview')
    Assert-True ($null -ne $document) "$section preview is not JSON"
    if ($null -eq $document) { continue }
    Assert-True ($document.schemaVersion -eq 1) "$section preview schemaVersion"
    Assert-True ($document.kind -eq 'hardware') "$section preview kind"
    Assert-True ($document.section -eq $section.ToLowerInvariant()) "$section preview section"
    Assert-True (@($document.queries).Count -ge 1) "$section preview lists no queries"
    Assert-True ($null -eq $document.observations) "$section preview must not run queries"
    Assert-True (@($document.availabilityStates).Count -eq 5) "$section preview availability states"
    Assert-True ($null -ne $document.bounds) "$section preview must publish its bounds"
    Assert-True ($document.bounds.maxObservations -gt 0) "$section preview observation bound"
    Assert-True ($document.bounds.sectionBudgetMilliseconds -gt 0) "$section preview section budget"
    if ($section -eq 'Storage') {
        Assert-True (-not [string]::IsNullOrWhiteSpace($document.selection)) 'storage preview must explain device selection'
    } else {
        Assert-True ($null -eq $document.selection) "$section preview must not publish storage selection text"
    }
}

$rejected = $false
try {
    & powershell.exe -NoLogo -NoProfile -NonInteractive -File $script -Section Printer -Preview 2>&1 | Out-Null
    $rejected = $LASTEXITCODE -ne 0
} catch {
    $rejected = $true
}
Assert-True $rejected 'an unsupported section must be rejected'

# --- simulated storage: selection gates the detailed counters ---------------

$selected = Invoke-Collector -Arguments @('-Section', 'Storage', '-Simulate', $simulation, '-DiskSerialNumber', 'FIXTURE-0001')
Assert-True ($null -ne $selected) 'simulated storage with a selection is not JSON'
if ($null -ne $selected) {
    Assert-True ($selected.evidenceSource -eq 'synthetic') 'simulated output must be marked synthetic'
    Assert-True ($selected.status -eq 'partial') 'simulated storage status'
    $wear = Get-Observation $selected 'disk-0-wear'
    Assert-True ($wear.Count -eq 1 -and $wear[0].availability -eq 'observed' -and $wear[0].value -eq 0) 'a genuine zero counter must be an observed reading'
    $writes = Get-Observation $selected 'disk-0-writeErrorsTotal'
    Assert-True ($writes.Count -eq 1 -and $writes[0].value -eq 7) 'observed write error counter'
    $reads = Get-Observation $selected 'disk-0-readErrorsTotal'
    Assert-True ($reads.Count -eq 1 -and $reads[0].availability -eq 'unavailable' -and $null -eq $reads[0].value) 'a null counter must stay unavailable'
    Assert-True ((Get-Observation $selected 'disk-0-serial').Count -eq 1) 'identity must include the serial used for selection'
    Assert-True ((Get-Observation $selected 'disk-1-model').Count -eq 1) 'unselected disks must still be listed'
    Assert-True ((Get-Observation $selected 'disk-1-wear').Count -eq 0) 'unselected disks must not have counters queried'
}

$unselected = Invoke-Collector -Arguments @('-Section', 'Storage', '-Simulate', $simulation)
Assert-True ($null -ne $unselected) 'simulated storage without a selection is not JSON'
if ($null -ne $unselected) {
    $gate = Get-Observation $unselected 'reliability-selection'
    Assert-True ($gate.Count -eq 1 -and $gate[0].availability -eq 'unavailable') 'counters must not be queried without a confirmed device'
    $counterRows = @($unselected.observations | Where-Object { $_.source -eq 'Get-StorageReliabilityCounter' -and $_.availability -eq 'observed' })
    Assert-True ($counterRows.Count -eq 0) 'no disk may have detailed counters read without a selection'
}

$mismatched = Invoke-Collector -Arguments @('-Section', 'Storage', '-Simulate', $simulation, '-DiskSerialNumber', 'NO-SUCH-DISK')
Assert-True ($null -ne $mismatched) 'simulated storage with a wrong serial is not JSON'
if ($null -ne $mismatched) {
    $gate = Get-Observation $mismatched 'reliability-selection'
    Assert-True ($gate.Count -eq 1 -and $gate[0].availability -eq 'error') 'a selection that matches nothing must report an error'
}

# --- simulated battery: zero sentinel versus a real zero --------------------

$battery = Invoke-Collector -Arguments @('-Section', 'Battery', '-Simulate', $simulation)
Assert-True ($null -ne $battery) 'simulated battery is not JSON'
if ($null -ne $battery) {
    $design = Get-Observation $battery 'battery-0-designCapacity'
    Assert-True ($design.Count -eq 1 -and $design[0].value -eq 61300) 'observed design capacity'
    $full = Get-Observation $battery 'battery-0-fullChargeCapacity'
    Assert-True ($full.Count -eq 1 -and $full[0].value -eq 45200) 'observed full charge capacity'
    $sentinelDesign = Get-Observation $battery 'battery-1-designCapacity'
    Assert-True ($sentinelDesign.Count -eq 1 -and $sentinelDesign[0].availability -eq 'unsupported') 'a zero capacity must be an unsupported sentinel'
    Assert-True ($null -eq $sentinelDesign[0].value) 'an unsupported sentinel must not carry a value'
    $zeroCharge = Get-Observation $battery 'battery-1-chargeRemaining'
    Assert-True ($zeroCharge.Count -eq 1 -and $zeroCharge[0].availability -eq 'observed' -and $zeroCharge[0].value -eq 0) 'zero percent charge is a real reading, not a sentinel'
}

# --- simulated thermal: firmware zone, N/A, malformed row, hostile name -----

$thermal = Invoke-Collector -Arguments @('-Section', 'Thermal', '-Simulate', $simulation)
Assert-True ($null -ne $thermal) 'simulated thermal is not JSON'
if ($null -ne $thermal) {
    $zone = Get-Observation $thermal 'zone-0-temperature'
    Assert-True ($zone.Count -eq 1 -and $zone[0].value -eq 25.1) 'firmware zone conversion from tenths of a kelvin'
    Assert-True ($zone[0].kind -eq 'firmware_zone') 'an ACPI zone must be labelled a firmware zone'
    $blankZone = Get-Observation $thermal 'zone-1-temperature'
    Assert-True ($blankZone.Count -eq 1 -and $blankZone[0].availability -eq 'unavailable' -and $null -eq $blankZone[0].value) 'a zone reporting zero kelvin tenths must be unavailable'
    $memory = Get-Observation $thermal 'gpu-0-memoryTemperature'
    Assert-True ($memory.Count -eq 1 -and $memory[0].availability -eq 'unavailable') 'N/A must stay unavailable'
    $utilization = Get-Observation $thermal 'gpu-1-utilization'
    Assert-True ($utilization.Count -eq 1 -and $utilization[0].availability -eq 'unavailable') 'a non-numeric field must be unavailable, not zero'
    $unsupportedTemp = Get-Observation $thermal 'gpu-1-temperature'
    Assert-True ($unsupportedTemp.Count -eq 1 -and $unsupportedTemp[0].availability -eq 'unavailable') '[Not Supported] must stay unavailable'
    $malformed = @($thermal.observations | Where-Object { $_.id -like 'gpu-malformed-*' })
    Assert-True ($malformed.Count -eq 1 -and $malformed[0].availability -eq 'error') 'a row with the wrong column count must be reported as an error'
    Assert-True ((Get-Observation $thermal 'gpu-1-name').Count -eq 1) 'a row with a hostile name must still be parsed'
}

# --- simulated inventory: missing identity --------------------------------

$inventory = Invoke-Collector -Arguments @('-Section', 'Inventory', '-Simulate', $simulation)
Assert-True ($null -ne $inventory) 'simulated inventory is not JSON'
if ($null -ne $inventory) {
    $first = Get-Observation $inventory 'adapter-0'
    Assert-True ($first.Count -eq 1 -and $first[0].value -eq 'Fixture Graphics') 'observed adapter name'
    $second = Get-Observation $inventory 'adapter-1'
    Assert-True ($second.Count -eq 1 -and $second[0].value -eq 'unknown adapter') 'a blank adapter name must be labelled, not invented'
    $driver = Get-Observation $inventory 'adapter-1-driver'
    Assert-True ($driver.Count -eq 1 -and $driver[0].availability -eq 'unavailable') 'a missing driver version must be unavailable'
}

# --- native bounded snapshot: four sections, no unbounded work -------------

foreach ($section in @('Inventory', 'Storage', 'Battery', 'Thermal')) {
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $live = Invoke-Collector -Arguments @('-Section', $section)
    $clock.Stop()
    Assert-True ($null -ne $live) "live $section run is not JSON"
    if ($null -eq $live) { continue }
    Assert-True ($live.schemaVersion -eq 1) "live $section schemaVersion"
    Assert-True ($live.section -eq $section.ToLowerInvariant()) "live $section section"
    Assert-True ($live.evidenceSource -eq 'collected') "live $section must be marked collected"
    Assert-True (@('observed', 'partial', 'unavailable') -contains $live.status) "live $section status out of range: $($live.status)"
    Assert-True (@($live.observations).Count -gt 0) "live $section returned no observations"
    Assert-True (@($live.observations).Count -le 256) "live $section exceeded the observation bound"
    Assert-True ($clock.ElapsedMilliseconds -lt 60000) "live $section exceeded the outer bound"
}

$liveStorage = Invoke-Collector -Arguments @('-Section', 'Storage')
if ($null -ne $liveStorage) {
    $counters = @($liveStorage.observations | Where-Object { $_.source -eq 'Get-StorageReliabilityCounter' -and $_.availability -eq 'observed' })
    Assert-True ($counters.Count -eq 0) 'a live run without a confirmed device must not read detailed counters'
}

# --- normalization path: simulated collector output into the Python normalizer

$python = Get-Command python -ErrorAction SilentlyContinue
if ($null -ne $python) {
    $normalizedRaw = (& powershell.exe -NoLogo -NoProfile -NonInteractive -File $script -Section Battery -Simulate $simulation 2>$null | Out-String)
    Assert-True (-not [string]::IsNullOrWhiteSpace($normalizedRaw)) 'the simulated battery section produced no output to normalize'

    # Hand the document over as a file rather than through a pipe: pipeline encoding
    # and empty-input failures differ between shells and are not what this checks.
    $documentPath = Join-Path ([IO.Path]::GetTempPath()) ('hardware-evidence-' + [guid]::NewGuid().ToString('n') + '.json')
    $normalized = $null
    try {
        [IO.File]::WriteAllText($documentPath, $normalizedRaw, (New-Object System.Text.UTF8Encoding($false)))
        $normalized = (& $python.Source $normalizer normalize --input $documentPath --format json) | Out-String | ConvertFrom-Json
    } catch {
        Assert-True $false "the normalizer raised: $($_.Exception.Message)"
    } finally {
        Remove-Item -LiteralPath $documentPath -ErrorAction SilentlyContinue
    }
    Assert-True ($null -ne $normalized) 'simulated battery output did not normalize'
    if ($null -ne $normalized) {
        Assert-True ($normalized.kind -eq 'hardware-evidence') 'normalized kind'
        Assert-True ($normalized.provenance.origin -eq 'synthetic') 'normalizer must carry synthetic provenance'
        $derived = @($normalized.derived.batteries)
        Assert-True ($derived.Count -eq 1 -and $derived[0].device -eq 'battery-0') 'normalizer must derive one battery'
        Assert-True ($derived[0].retainedCapacityPercent -eq 73.7) 'normalizer retained percent'
        Assert-True ($derived[0].capacityLostWh -eq 16.1) 'normalizer capacity lost'
        $incomplete = @($normalized.derived.incomplete | ForEach-Object { $_.device })
        Assert-True ($incomplete -contains 'battery-1') 'a battery missing a figure must be named, not dropped'
    }
}

if ($failures.Count -gt 0) {
    # A failure on a machine with different hardware needs the actual output to diagnose.
    foreach ($document in @($thermal, $battery, $selected, $inventory)) {
        if ($null -ne $document) {
            Write-Output ("DIAGNOSTIC " + $document.section + " " + ($document | ConvertTo-Json -Depth 6 -Compress))
        }
    }
    $failures | ForEach-Object { Write-Error $_ }
    exit 1
}
Write-Output 'pc-hardware fixtures passed'
exit 0
