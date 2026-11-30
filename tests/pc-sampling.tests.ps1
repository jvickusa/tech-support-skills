$ErrorActionPreference = 'Stop'
$scripts = Join-Path (Split-Path $PSScriptRoot) 'skills/pc-diagnostics/scripts'
. (Join-Path $scripts 'sampling.ps1')

function Assert-Value($Expected, $Actual) {
    if ($Expected -cne $Actual) { throw "Expected [$Expected], got [$Actual]" }
}

function Get-Snapshot($Data) {
    $rows = @{}
    foreach ($entry in $Data.rows) { $rows[$entry.id] = $entry }
    @{
        elapsedMilliseconds = $Data.elapsedMilliseconds
        limited = $Data.limited
        attempted = $Data.rows.Count
        rows = $rows
    }
}

$fixture = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'fixtures/pc-process-windows.json') -Raw | ConvertFrom-Json
$previous = Get-Snapshot $fixture.previous
$current = Get-Snapshot $fixture.current
$window = Get-ProcessWindow $previous $current
Assert-Value 2200 $window.elapsedMilliseconds
Assert-Value 3 $window.matchedCount
Assert-Value $true $window.enumerationLimited
Assert-Value 2 $window.busiest.Count
Assert-Value 3.5 $window.busiest[0].cpuSeconds
Assert-Value 1.5 $window.busiest[1].cpuSeconds
Assert-Value $null $window.busiest[0].processName
$named = Get-ProcessWindow $previous $current -IncludeProcessNames
Assert-Value 'FixtureWorker' $named.busiest[0].processName
Assert-Value $null $named.busiest[1].processName
Assert-Value $null (Get-ProcessWindow $null $current)
Assert-Value $null (Get-ProcessWindow $current $previous)
Assert-Value $null (Get-ProcessWindow $current $current)
Assert-Value $null (Get-CounterValue $null)
Assert-Value $null (Get-CounterValue @{ Status = 42; CookedValue = 0 })
Assert-Value $null (Get-CounterValue @{ Status = 0; CookedValue = [double]::NaN })
Assert-Value $null (Get-CounterValue @{ Status = 0; CookedValue = -1 })
Assert-Value 0 (Get-CounterValue @{ Status = 1; CookedValue = 0 })
Assert-Value 42.125 (Get-CounterValue @{ Status = 0; CookedValue = 42.1252 })

$collector = Join-Path $scripts 'collect.ps1'
$preview = & $collector -Phase Symptom -Samples 15 -Preview | ConvertFrom-Json
Assert-Value 'symptom' $preview.phase
Assert-Value 45000 $preview.deadlineMilliseconds
Assert-Value 15 $preview.sampleCount
Assert-Value $false $preview.includeProcessNames
try {
    & $collector -Phase Symptom -Samples 16 -Preview
    throw 'Sample count was accepted.'
} catch [System.Management.Automation.ParameterBindingException] { }

function Invoke-FixtureChild($Command, $Deadline, $MaxRows) {
    $executable = if ($PSVersionTable.PSEdition -eq 'Desktop') { 'powershell.exe' } else { 'pwsh.exe' }
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = Join-Path $PSHOME $executable
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($Command))
    $start.Arguments = "-NoLogo -NoProfile -NonInteractive -EncodedCommand $encoded"
    $start.UseShellExecute = $false
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $start.CreateNoWindow = $true
    Read-LocalCapture $start $Deadline $MaxRows
}

$capture = Invoke-FixtureChild '[Console]::WriteLine($PID); Start-Sleep 60' 2500 3
Assert-Value 'timeout' $capture.termination
Assert-Value 1 $capture.rows.Count
Assert-Value $null (Get-Process -Id $capture.rows[0] -ErrorAction SilentlyContinue |
    Wait-Process -Timeout 3)
Assert-Value $null (Get-Process -Id $capture.rows[0] -ErrorAction SilentlyContinue)

$capture = Invoke-FixtureChild '[Console]::WriteLine(1); [Console]::WriteLine(2)' 5000 1
Assert-Value 'output-limit' $capture.termination
Assert-Value 1 $capture.rows.Count
Assert-Value 1 $capture.rows[0]

$capture = Invoke-FixtureChild '[Console]::WriteLine(1); exit 1' 5000 3
Assert-Value 'unavailable' $capture.termination
Assert-Value 1 $capture.rows.Count
