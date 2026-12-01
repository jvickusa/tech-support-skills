#Requires -Version 5.1
$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot '..\skills\pc-diagnostics\scripts\collect-hardware.ps1'
$failures = New-Object System.Collections.ArrayList

function Assert-True {
    param([bool]$Condition, [string]$Message)
    if (-not $Condition) { [void]$failures.Add($Message) }
}

Assert-True (Test-Path -LiteralPath $script) 'collector script is missing'

$bytes = [IO.File]::ReadAllBytes((Resolve-Path -LiteralPath $script).Path)
$nonAscii = @($bytes | Where-Object { $_ -gt 127 })
Assert-True ($nonAscii.Count -eq 0) "collector must stay ASCII for Windows PowerShell 5.1, found $($nonAscii.Count) bytes"

$text = [IO.File]::ReadAllText((Resolve-Path -LiteralPath $script).Path)
Assert-True ($text -notmatch 'Start-Process.*-Verb\s+RunAs') 'collector must not elevate'
Assert-True ($text -notmatch 'Set-ItemProperty|Remove-Item|New-Item|Out-File') 'collector must not write or change state'

foreach ($section in @('Inventory', 'Storage', 'Battery', 'Thermal')) {
    $preview = & powershell.exe -NoLogo -NoProfile -NonInteractive -File $script -Section $section -Preview 2>&1
    $document = $null
    try { $document = $preview | ConvertFrom-Json } catch { }
    Assert-True ($null -ne $document) "$section preview is not JSON"
    if ($null -eq $document) { continue }
    Assert-True ($document.schemaVersion -eq 1) "$section preview schemaVersion"
    Assert-True ($document.kind -eq 'hardware') "$section preview kind"
    Assert-True ($document.section -eq $section.ToLowerInvariant()) "$section preview section"
    Assert-True (@($document.queries).Count -ge 1) "$section preview lists no queries"
    Assert-True ($null -eq $document.observations) "$section preview must not run queries"
    Assert-True (@($document.availabilityStates).Count -eq 5) "$section preview availability states"
}

$rejected = $false
try {
    & powershell.exe -NoLogo -NoProfile -NonInteractive -File $script -Section Printer -Preview 2>&1 | Out-Null
} catch {
    $rejected = $true
}
if (-not $rejected) {
    $exit = $LASTEXITCODE
    $rejected = $exit -ne 0
}
Assert-True $rejected 'an unsupported section must be rejected'

if ($failures.Count -gt 0) {
    $failures | ForEach-Object { Write-Error $_ }
    exit 1
}
Write-Output 'pc-hardware fixtures passed'
exit 0
