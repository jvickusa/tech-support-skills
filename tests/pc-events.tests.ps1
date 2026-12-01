$ErrorActionPreference = 'Stop'
$scripts = Join-Path $PSScriptRoot '../skills/pc-diagnostics/scripts'
. (Join-Path $scripts 'events.ps1')

function Assert-Equal {
    param($Actual, $Expected, [string]$Label)
    if ($Actual -cne $Expected -or ($null -eq $Actual) -ne ($null -eq $Expected)) {
        throw "$Label expected '$Expected', got '$Actual'"
    }
}
function Assert-Rejected {
    param([scriptblock]$Action, [string]$Label)
    try { & $Action | Out-Null }
    catch { return }
    throw "$Label accepted invalid input"
}

$start = ConvertTo-IncidentTime '2026-11-01T01:10:00-05:00'
$end = ConvertTo-IncidentTime '2026-11-01T01:10:00-06:00'
Assert-Equal $start.ToString('o') '2026-11-01T06:10:00.0000000Z' 'First DST hour'
Assert-Equal ($end - $start).TotalHours 1 'Second DST hour'
Assert-Equal (ConvertTo-IncidentTime '2026-11-01T06:10:00Z') $start 'Explicit UTC'
foreach ($invalid in '2026-11-01T01:10:00', '2026-02-29T01:10:00Z', '2026-11-01T01:10:00+15:00',
    '2026-11-01T01:10:00Z ', '2026-11-01T01:10:00Z" -CollectWorker') {
    Assert-Rejected { ConvertTo-IncidentTime $invalid } "Timestamp $invalid"
}
$collector = Join-Path $scripts 'collect-events.ps1'
Assert-Rejected { & $collector -Start '2026-11-01T01:10:00Z' -End '2026-11-01T01:11:00Z' -CollectWorker -Preview } 'Internal worker mode'
Assert-Rejected { & $collector -Start '2026-11-01T01:10:00Z' -End '2026-11-02T01:10:01Z' -Preview } 'Max duration'
Assert-Rejected { & $collector -Start '2026-11-01T01:10:00Z' -End '2026-11-01T01:10:00Z' -Preview } 'Empty window'
$preview = & $collector -Start '2026-11-01T01:10:00Z' -End '2026-11-02T01:10:00Z' -Profile App -Preview |
    ConvertFrom-Json
Assert-Equal ($preview.queries.name -join ',') 'system-failures,application,updates' 'App preview groups'
Assert-Equal $preview.maxEventsPerQuery 40 'Preview cap'
Assert-Equal $preview.deadlineMilliseconds 30000 'Preview deadline'

$ns = 'http://schemas.microsoft.com/win/2004/08/events/event'
$queries = Get-IncidentQueries General
$fixturePath = Join-Path $PSScriptRoot 'fixtures/pc-incident-events.json'
foreach ($case in (Get-Content $fixturePath -Raw | ConvertFrom-Json)) {
    $event = [pscustomobject]@{
        LogName = $case.channel; ProviderName = $case.provider; Id = $case.eventId
        Version = $case.version; RecordId = 937; TimeCreated = $start
        TestXml = "<Event xmlns='$ns'><EventData>$($case.data)</EventData></Event>"
    }
    Add-Member -InputObject $event -MemberType ScriptMethod -Name ToXml -Value { $this.TestXml }
    $query = $queries | Where-Object name -eq $case.query
    $row = ConvertTo-IncidentEvent $event $query $start $end
    $label = "$($case.provider)/$($case.eventId)/$($case.version)"
    if ($case.rejected) {
        Assert-Equal $row $null $label
        continue
    }
    Assert-Equal $row.fieldStatus $case.fieldStatus "$label field status"
    Assert-Equal $row.loggedAtUtc $start.ToString('o') "$label start included"
    Assert-Equal $row.recordId 937 "$label record identity"
    $keys = @($case.fields.PSObject.Properties.Name | Where-Object { $_ } | Sort-Object)
    Assert-Equal (($row.fields.Keys | Sort-Object) -join ',') ($keys -join ',') "$label field allowlist"
    foreach ($key in $keys) {
        Assert-Equal $row.fields[$key] $case.fields.$key "$label $key"
    }
    if (($row | ConvertTo-Json -Depth 5) -match 'PRIVATE|TestXml') { throw 'Private payload exposed' }
    $event.TimeCreated = $end
    $boundary = ConvertTo-IncidentEvent $event $query $start $end
    Assert-Equal $boundary.loggedAtUtc $end.ToString('o') "$label end included"
    $event.TimeCreated = $end.AddTicks(1)
    Assert-Equal (ConvertTo-IncidentEvent $event $query $start $end) $null "$label outside window"
    $event.TimeCreated = $null
    Assert-Equal (ConvertTo-IncidentEvent $event $query $start $end) $null "$label missing timestamp"
}

$filter = New-IncidentFilter ($queries | Where-Object name -eq 'system-failures') $start $end
$predicate = $filter.QueryList.Query.Select.'#text'
if (-not $predicate.Contains("(Provider[@Name='Microsoft-Windows-Kernel-Power'] and (EventID=41))") -or
    -not $predicate.Contains("@SystemTime >= '$($start.ToString('o'))'") -or
    -not $predicate.Contains("@SystemTime <= '$($end.ToString('o'))'")) {
    throw 'Expected provider-specific and inclusive UTC predicates'
}
Assert-Rejected { Get-IncidentNamedData '<!DOCTYPE Event [<!ENTITY data SYSTEM "file:///private.txt">]><Event />' @('BugcheckCode') } 'External entity'
Assert-Rejected { Get-IncidentNamedData ('x' * 65537) @('BugcheckCode') } 'Oversized XML'
Assert-Rejected { Get-IncidentNamedData '<Event' @('BugcheckCode') } 'Malformed XML'
Assert-Equal (Get-IncidentQueryFailure @{ FullyQualifiedErrorId = 'NoMatchingEventsFound,Cmdlet' }) 'no-matches' 'No matches'
Assert-Equal (Get-IncidentQueryFailure @{ FullyQualifiedErrorId = 'NoMatchingLogsFound,Cmdlet' }) 'missing-channel' 'Missing channel'
$wrapped = [Exception]::new('Wrapper', [UnauthorizedAccessException]::new('PRIVATE'))
Assert-Equal (Get-IncidentQueryFailure @{ FullyQualifiedErrorId = 'LogInfoUnavailable,Cmdlet'; Exception = $wrapped }) 'access-denied' 'Wrapped ACL error'
Assert-Equal (Get-IncidentQueryFailure @{ FullyQualifiedErrorId = 'FilterError,Cmdlet' }) 'query-error' 'Other query error'
'PC incident event fixtures passed.'
