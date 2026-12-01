#Requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Start,
    [Parameter(Mandatory)][string]$End,
    [ValidateSet('Startup', 'Restart', 'App', 'General')][string]$Profile = 'General',
    [switch]$Preview,
    [Parameter(DontShow)][switch]$CollectWorker
)

# Prevent accidental use of the child protocol outside the bounded parent capture.
if ($CollectWorker -and $env:PC_DIAGNOSTICS_EVENT_CHILD -ne '1') {
    throw 'CollectWorker is internal. Run the public collector without this switch.'
}
$ErrorActionPreference = 'Stop'
$WarningPreference = 'SilentlyContinue'
. (Join-Path $PSScriptRoot 'events.ps1')
. (Join-Path $PSScriptRoot 'sampling.ps1')

$startUtc = ConvertTo-IncidentTime $Start
$endUtc = ConvertTo-IncidentTime $End
if ($endUtc -le $startUtc -or ($endUtc - $startUtc).TotalHours -gt 24) {
    throw 'End must follow Start by no more than 24 hours.'
}

$deadline = 30000
$cap = 40
$queries = @(Get-IncidentQueries $Profile)
if ($Preview) {
    [ordered]@{
        scope = 'Local Windows event logs. No network requests or file writes. JSON to standard output.'
        profile = $Profile
        startUtc = $startUtc.ToString('o')
        endUtc = $endUtc.ToString('o')
        queries = $queries
        maxEventsPerQuery = $cap
        deadlineMilliseconds = $deadline
    } | ConvertTo-Json -Depth 6 -Compress
    return
}
if ([Environment]::OSVersion.Platform -ne 'Win32NT') { throw 'Run locally on the affected Windows PC.' }

if (-not $CollectWorker) {
    $executable = if ($PSVersionTable.PSEdition -eq 'Desktop') { 'powershell.exe' } else { 'pwsh.exe' }
    $process = [Diagnostics.ProcessStartInfo]::new()
    $process.FileName = Join-Path $PSHOME $executable
    $process.Arguments = '-NoLogo -NoProfile -NonInteractive -File "{0}" -Start "{1}" -End "{2}" -Profile "{3}" -CollectWorker' -f
        $PSCommandPath, $Start, $End, $Profile
    $process.UseShellExecute = $false
    $process.EnvironmentVariables['PC_DIAGNOSTICS_EVENT_CHILD'] = '1'
    $process.RedirectStandardOutput = $true
    $process.RedirectStandardError = $true
    $process.CreateNoWindow = $true
    $capture = Read-LocalCapture $process $deadline ($queries.Count * ($cap + 1))
    $events = @($capture.rows | Where-Object kind -eq 'event' |
        Sort-Object loggedAtUtc, channel, recordId, provider, eventId)
    $coverage = foreach ($query in $queries) {
        $result = $capture.rows | Where-Object { $_.kind -eq 'coverage' -and $_.query -eq $query.name }
        [ordered]@{
            query = $query.name
            channel = $query.channel
            status = $(if ($null -ne $result) { $result.status } else { 'incomplete' })
            events = @($events | Where-Object query -eq $query.name).Count
            dropped = $(if ($null -ne $result) { $result.dropped })
        }
    }
    [ordered]@{
        schemaVersion = 1
        profile = $Profile
        startUtc = $startUtc.ToString('o')
        endUtc = $endUtc.ToString('o')
        collectedAtUtc = [datetime]::UtcNow.ToString('o')
        termination = $capture.termination
        maxEventsPerQuery = $cap
        coverage = @($coverage)
        events = $events
    } | ConvertTo-Json -Depth 7 -Compress
    return
}

foreach ($query in $queries) {
    $status = 'observed'
    $seen = 0
    $dropped = 0
    try {
        $log = Get-WinEvent -ListLog $query.channel
        if (-not $log.IsEnabled) {
            $status = 'disabled-channel'
        } else {
            $filter = New-IncidentFilter $query $startUtc $endUtc
            Get-WinEvent -FilterXml $filter -MaxEvents ($cap + 1) | ForEach-Object {
                $seen++
                try {
                    if ($seen -le $cap) {
                        try { $row = ConvertTo-IncidentEvent $_ $query $startUtc $endUtc }
                        catch { $row = $null }
                        if ($null -eq $row) { $dropped++ }
                        else { $row | ConvertTo-Json -Depth 5 -Compress }
                    }
                } finally { $_.Dispose() }
            }
            if ($seen -gt $cap) { $status = 'capped' }
            elseif ($dropped -gt 0) { $status = 'partial' }
        }
    }
    catch { $status = Get-IncidentQueryFailure $_ }
    @{ kind = 'coverage'; query = $query.name; status = $status; dropped = $dropped } | ConvertTo-Json -Compress
}
