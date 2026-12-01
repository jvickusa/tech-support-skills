function ConvertTo-IncidentTime {
    param([string]$Value)

    $instant = [DateTimeOffset]::MinValue
    $culture = [Globalization.CultureInfo]::InvariantCulture
    if ($Value -cnotmatch '\A[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|[+-][0-9]{2}:[0-9]{2})\z' -or
        -not [DateTimeOffset]::TryParseExact($Value, 'yyyy-MM-ddTHH:mm:ssK', $culture, 'None', [ref]$instant)) {
        throw 'Use ISO 8601 with seconds and an explicit UTC offset, for example 2026-01-15T14:30:00-06:00.'
    }
    $instant.UtcDateTime
}

function Get-IncidentQueries {
    param([string]$Profile)

    $system = 'System'
    $power = 'Microsoft-Windows-Kernel-Power'
    $boot = 'Microsoft-Windows-Diagnostics-Performance'
    $queries = @(
        @{ name = 'lifecycle'; channel = $system; providers = @{
            'Microsoft-Windows-Kernel-General' = @(12, 13); 'User32' = @(1074); 'EventLog' = @(6005, 6006, 6008)
        }}
        @{ name = 'boot-performance'; channel = "$boot/Operational"; providers = @{ $boot = @(100) }}
        @{ name = 'system-failures'; channel = $system; providers = @{
            $power = @(41); 'Microsoft-Windows-WER-SystemErrorReporting' = @(1001)
            'Microsoft-Windows-WHEA-Logger' = @(17, 18, 19); 'Display' = @(4101)
        }}
        @{ name = 'application'; channel = 'Application'; providers = @{
            'Application Error' = @(1000); 'Application Hang' = @(1002); 'Windows Error Reporting' = @(1001)
        }}
        @{ name = 'updates'; channel = $system; providers = @{ 'Microsoft-Windows-WindowsUpdateClient' = @(19, 20) }}
        @{ name = 'sleep-wake'; channel = $system; providers = @{
            $power = @(42, 107, 506, 507); 'Microsoft-Windows-Power-Troubleshooter' = @(1)
        }}
    )
    $selection = @{
        Startup = @('lifecycle', 'boot-performance', 'updates', 'sleep-wake')
        Restart = @('lifecycle', 'system-failures', 'updates', 'sleep-wake')
        App = @('application', 'system-failures', 'updates')
        General = $queries.name
    }
    $queries | Where-Object { $_.name -in $selection[$Profile] }
}

function New-IncidentFilter {
    param($Query, [datetime]$StartUtc, [datetime]$EndUtc)

    # Values in the XPath are fixed provider names/IDs and canonical UTC timestamps.
    $providers = foreach ($provider in ($Query.providers.Keys | Sort-Object)) {
        $ids = ($Query.providers[$provider] | ForEach-Object { "EventID=$_" }) -join ' or '
        "(Provider[@Name='$provider'] and ($ids))"
    }
    $startText = $StartUtc.ToString('o')
    $endText = $EndUtc.ToString('o')
    $xpath = "*[System[($($providers -join ' or ')) and TimeCreated[@SystemTime >= '$startText' and @SystemTime <= '$endText']]]"
    $channel = $Query.channel
    $escapedXPath = [Security.SecurityElement]::Escape($xpath)
    [xml]"<QueryList><Query Id='0' Path='$channel'><Select Path='$channel'>$escapedXPath</Select></Query></QueryList>"
}

function Get-IncidentNamedData {
    param([string]$XmlText, [string[]]$Names)

    if ($XmlText.Length -gt 65536) { throw 'Event XML exceeds the parser limit.' }
    $settings = [Xml.XmlReaderSettings]::new()
    $settings.DtdProcessing = 'Prohibit'
    $settings.XmlResolver = $null
    $settings.MaxCharactersInDocument = 65536
    $source = [IO.StringReader]::new($XmlText)
    $reader = [Xml.XmlReader]::Create($source, $settings)
    try {
        $document = [Xml.XmlDocument]::new()
        $document.XmlResolver = $null
        $document.Load($reader)
        $ns = [Xml.XmlNamespaceManager]::new($document.NameTable)
        $ns.AddNamespace('e', 'http://schemas.microsoft.com/win/2004/08/events/event')
        $values = @{}
        foreach ($node in $document.SelectNodes('/e:Event/e:EventData/e:Data[@Name]', $ns)) {
            $name = $node.GetAttribute('Name')
            if ($name -cnotin $Names) { continue }
            if ($values.ContainsKey($name) -or @($node.ChildNodes | Where-Object NodeType -ne 'Text').Count) {
                $values[$name] = $null
            } else { $values[$name] = $node.InnerText }
        }
        $values
    }
    finally { $reader.Dispose(); $source.Dispose() }
}

function ConvertTo-IncidentNumber {
    param([string]$Value, [switch]$Hex)

    [uint32]$number = 0
    $culture = [Globalization.CultureInfo]::InvariantCulture
    if ($Hex) {
        if ($Value -cmatch '\A(?:0[xX])?([0-9a-fA-F]{8})\z' -and
            [uint32]::TryParse($Matches[1], 'AllowHexSpecifier', $culture, [ref]$number)) { return $number }
    } elseif ($Value -cmatch '\A[0-9]{1,10}\z' -and
        [uint32]::TryParse($Value, 'None', $culture, [ref]$number)) { return $number }
    $null
}

function Get-IncidentFields {
    param($Event)

    $key = '{0}/{1}/{2}' -f $Event.ProviderName, $Event.Id, $Event.Version
    switch -Regex ($key) {
        '^Microsoft-Windows-Kernel-Power/41/(?:[1-9]|10)$' {
            $data = Get-IncidentNamedData ($Event.ToXml()) @('BugcheckCode')
            $code = ConvertTo-IncidentNumber $data.BugcheckCode
            return @{
                bugcheckCodeDecimal = $code
                bugcheckCodeHex = $(if ($null -ne $code) { '0x{0:X8}' -f $code })
            }
        }
        '^Microsoft-Windows-Diagnostics-Performance/100/[12]$' {
            $data = Get-IncidentNamedData ($Event.ToXml()) @('BootTime')
            return @{
                bootTimeMilliseconds = ConvertTo-IncidentNumber $data.BootTime
            }
        }
        '^Microsoft-Windows-WER-SystemErrorReporting/1001/1$' {
            $data = Get-IncidentNamedData ($Event.ToXml()) @('param1')
            $code = $null
            if ($data.param1 -cmatch '\A(0[xX][0-9a-fA-F]{8})(?:\z| \()') {
                $code = ConvertTo-IncidentNumber $Matches[1] -Hex
            }
            return @{ bugcheckCodeHex = $(if ($null -ne $code) { '0x{0:X8}' -f $code }) }
        }
        '^Application Error/1000/0$' {
            $data = Get-IncidentNamedData ($Event.ToXml()) @('ExceptionCode')
            $code = ConvertTo-IncidentNumber $data.ExceptionCode -Hex
            return @{ exceptionCodeHex = $(if ($null -ne $code) { '0x{0:X8}' -f $code }) }
        }
        '^Windows Error Reporting/1001/0$' {
            $data = Get-IncidentNamedData ($Event.ToXml()) @('EventName')
            $name = $data.EventName
            return @{ reportType = $(if ($name -cin @('APPCRASH', 'BEX', 'BEX64', 'AppHangB1', 'AppHangXProcB1',
                'BlueScreen', 'LiveKernelEvent')) { $name }) }
        }
        default { return $null }
    }
}

function ConvertTo-IncidentEvent {
    param($Event, $Query, [datetime]$StartUtc, [datetime]$EndUtc)

    if ($Event.LogName -ne $Query.channel -or -not $Event.ProviderName -or
        $Event.Id -notin $Query.providers[$Event.ProviderName] -or $null -eq $Event.TimeCreated) { return }
    $loggedAt = $Event.TimeCreated.ToUniversalTime()
    if ($loggedAt -lt $StartUtc -or $loggedAt -gt $EndUtc) { return }

    $fields = $null
    $fieldStatus = 'metadata-only'
    try {
        $fields = Get-IncidentFields $Event
        if ($null -ne $fields) {
            $present = @($fields.Values | Where-Object { $null -ne $_ }).Count
            $fieldStatus = if ($present -eq $fields.Count) { 'observed' }
                elseif ($present -gt 0) { 'partial' } else { 'unavailable' }
        }
    } catch { $fieldStatus = 'unavailable' }

    [ordered]@{
        kind = 'event'
        query = $Query.name
        loggedAtUtc = $loggedAt.ToString('o')
        channel = $Query.channel
        provider = $Event.ProviderName
        eventId = $Event.Id
        version = $Event.Version
        recordId = $Event.RecordId
        fieldStatus = $fieldStatus
        fields = $fields
    }
}

function Get-IncidentQueryFailure {
    param($Failure)

    $id = ($Failure.FullyQualifiedErrorId -split ',')[0]
    if ($id -eq 'NoMatchingEventsFound') { return 'no-matches' }
    if ($id -eq 'NoMatchingLogsFound') { return 'missing-channel' }
    if ($Failure.CategoryInfo.Category -eq 'PermissionDenied') { return 'access-denied' }
    for ($errorDetail = $Failure.Exception; $null -ne $errorDetail; $errorDetail = $errorDetail.InnerException) {
        if ($errorDetail -is [Diagnostics.Eventing.Reader.EventLogNotFoundException]) { return 'missing-channel' }
        if ($errorDetail -is [UnauthorizedAccessException] -or $errorDetail.HResult -eq -2147024891) {
            return 'access-denied'
        }
    }
    'query-error'
}
