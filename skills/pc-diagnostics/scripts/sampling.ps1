function Get-CounterValue {
    param($Sample)

    if ($null -eq $Sample -or $Sample.Status -notin 0, 1) { return $null }
    $value = $Sample.CookedValue
    if ($null -eq $value -or [double]::IsNaN($value) -or [double]::IsInfinity($value) -or $value -lt 0) {
        return $null
    }
    [math]::Round($value, 3)
}

function Get-ProcessWindow {
    param($Previous, $Current, [switch]$IncludeProcessNames)

    if ($null -eq $Previous) { return $null }
    $elapsed = $Current.elapsedMilliseconds - $Previous.elapsedMilliseconds
    if ($elapsed -le 0) { return $null }

    $matched = 0
    $active = foreach ($entry in $Current.rows.Values) {
        $prior = $Previous.rows[$entry.id]
        if ($null -eq $prior -or $entry.started -ne $prior.started -or
            $null -eq $entry.cpuSeconds -or $null -eq $prior.cpuSeconds) { continue }
        $delta = $entry.cpuSeconds - $prior.cpuSeconds
        if ($delta -lt 0 -or [double]::IsNaN($delta) -or [double]::IsInfinity($delta)) { continue }
        $matched++
        if ($delta -gt 0) {
            $row = [ordered]@{ cpuSeconds = [math]::Round($delta, 4) }
            if ($IncludeProcessNames -and $entry.name -cmatch '\A[A-Za-z0-9_. -]{1,64}\z') {
                $row.processName = $entry.name
            }
            [pscustomobject]$row
        }
    }

    @{
        elapsedMilliseconds = $elapsed
        attemptedBefore = $Previous.attempted
        attemptedAfter = $Current.attempted
        matchedCount = $matched
        enumerationLimited = $Previous.limited -or $Current.limited
        busiest = @($active | Sort-Object -Property @{ Expression = 'cpuSeconds'; Descending = $true }, 'processName' |
            Select-Object -First 5)
    }
}

function Read-LocalCapture {
    param([Diagnostics.ProcessStartInfo]$StartInfo, [int]$DeadlineMilliseconds, [int]$MaxRows)

    $clock = [Diagnostics.Stopwatch]::StartNew()
    $child = [Diagnostics.Process]::new()
    $child.StartInfo = $StartInfo
    $rows = [Collections.Generic.List[object]]::new()
    $status = 'completed'
    $started = $false
    try {
        $started = $child.Start()
        if (-not $started) { throw 'Collector process failed to start.' }
        $null = $child.StandardError.BaseStream.CopyToAsync([IO.Stream]::Null)
        while ($true) {
            $line = $child.StandardOutput.ReadLineAsync()
            while (-not $line.IsCompleted) {
                $remaining = $DeadlineMilliseconds - $clock.ElapsedMilliseconds
                if ($remaining -le 0) { break }
                $null = $line.Wait([int][math]::Min(250, $remaining))
            }
            if (-not $line.IsCompleted) {
                $status = 'timeout'
                break
            }
            if ($null -eq $line.Result) { break }
            if ($rows.Count -eq $MaxRows -or $line.Result.Length -gt 8192) {
                $status = 'output-limit'
                break
            }
            $rows.Add((ConvertFrom-Json -InputObject $line.Result -ErrorAction Stop))
        }
        if ($status -eq 'completed') {
            $remaining = [math]::Max(0, $DeadlineMilliseconds - $clock.ElapsedMilliseconds)
            if (-not $child.WaitForExit([int]$remaining)) { $status = 'timeout' }
            elseif ($child.ExitCode -ne 0) { $status = 'unavailable' }
        }
    }
    catch {
        $status = 'unavailable'
    }
    finally {
        if ($started -and -not $child.HasExited) {
            try { $child.Kill() }
            catch [InvalidOperationException] { }
        }
        $child.Dispose()
    }
    @{ rows = @($rows.ToArray()); termination = $status; elapsedMilliseconds = $clock.ElapsedMilliseconds }
}
