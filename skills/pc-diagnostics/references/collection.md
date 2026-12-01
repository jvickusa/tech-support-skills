# Optional local sampler on Windows 11

Use an ordinary PowerShell window on the affected Windows 11 PC. If PowerShell, CIM or the English Windows counter names are unavailable, use the [manual checks](windows.md). The sampler uses fixed local queries and emits JSON on standard output. From this skill directory, preview the requested commands.

```powershell
& .\scripts\collect.ps1 -Phase Inventory -Preview
& .\scripts\collect.ps1 -Phase Baseline -Samples 5 -Preview
```

After consent, run inventory once if useful. Capture a settled baseline, repeat with `-Phase Symptom` while the task occurs, then `-Phase Recovery` if it adds evidence. Predictable short tasks can be repeated within the window. Time the task independently.

```powershell
& .\scripts\collect.ps1 -Phase Inventory
& .\scripts\collect.ps1 -Phase Baseline -Samples 5
& .\scripts\collect.ps1 -Phase Symptom -Samples 5
```

Each phase runs in a child PowerShell with no profile. The default is five samples at a requested two-second interval. Timed phases accept 2–15 samples. Actual intervals can vary. The parent waits up to 45 seconds for the collector, stops its own child at the deadline, and retains completed rows. Ctrl+C aborts the run. A canceled terminal run may have no JSON summary. Do not use internal worker mode directly.

## Read the fields

- **Inventory** uses local CIM for build, Windows-visible physical memory in KiB, and fixed Windows system volume capacity and free bytes. The processor count is what the shell can use or see. A missing volume stays null. Other drives and disk health use manual checks.
- **Counters** use Windows performance samples. Processor Time is busy time, and its value can differ from the Task Manager display. Commit and its limit are in bytes, available memory in MiB, and Pages Input/sec in pages per second. PhysicalDisk(_Total) reports combined bytes per second. It cannot tell which disk was busy or whether a particular request was slow.
- **Process windows** compare cumulative processor seconds for the same PID and start time across adjacent samples. The first sample has no process window. Five positive deltas at most are returned per window from up to 1,024 processes inspected in PID order. Rows can be missed through the inspection limit, exits, short-lived work, or denied process properties. Read the attempted and matched counts and the limit flag. An empty list means no positive delta among the matched rows. Process seconds are comparable within their observed interval, and multiple threads can accumulate time in parallel. Use these as clues alongside activity in Task Manager.
- **Timing and availability** include sample UTC times and monotonic elapsed milliseconds. The counters and process snapshots are collected nearby in time. Use each process window's elapsed time for its own comparison. A null counter is unavailable and zero is a reported reading. A partial or timed-out capture can still have valid rows. `termination` describes the child, while `status` describes usable evidence.

By default the output omits process identities. If it matters to attribution, ask separately before adding `-IncludeProcessNames` to the preview and capture. Restricted-length executable labels can still expose sensitive app names. Omit labels from shared summaries unless reviewed. The collector does not emit paths, PIDs, process start times, usernames, hostnames, command lines, serials or credentials. It leaves no capture file. Use an approved private, local location if the user wants a saved report.

Primary references include [Get-Counter and localized names](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.diagnostics/get-counter?view=powershell-7.6), [Get-Process CPU seconds](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.management/get-process?view=powershell-5.1), [Windows memory counters](https://learn.microsoft.com/en-us/windows/win32/memory/memory-performance-information), [operating system inventory](https://learn.microsoft.com/en-us/windows/win32/cimwin32prov/win32-operatingsystem) and [logical disk capacity](https://learn.microsoft.com/en-us/windows/win32/cimwin32prov/win32-logicaldisk).

Hardware evidence is collected separately so the process and timing capture above never becomes a system inventory. `scripts/collect-hardware.ps1 -Section Inventory|Storage|Battery|Thermal -Preview` lists the read-only queries without running them. Run one section at a time after consent, at the same privilege level as the symptom report, and read every `availability` value literally: `unavailable`, `unsupported` and `permission_denied` are not zero and not healthy. Interpretation lives in [thermal](thermal.md), [power](power.md) and [storage health](storage-health.md).

The hardware collector follows the same parent-and-worker pattern as the capture above rather than the unbounded shape of a monitor. One section runs per invocation. The parent owns the advertised 15-second section deadline, reads the worker's JSON rows as they arrive, stops that worker when the budget expires, keeps the rows already emitted, and reports `termination` with a `timeout` status. A cooperative budget check and the CIM operation timeout stay in place as supplementary protection; neither is the overall deadline. `-CollectWorker` is internal and refuses to run without the marker the parent sets. Caps on devices, observations and output size are reported when they are hit.

Detailed storage counters are read only for the single device confirmed by `-DiskSerialNumber`, `-DiskFriendlyName`, or both together. When both are supplied they must name the same device, and a unique device is confirmed only from a complete inventory; a truncated or failed enumeration reads no counters at all. Because the storage provider has no per-call timeout, it is not queried when a bounded session cannot be created.

`-Simulate <file>` replays provider-shaped rows through the same formatting path for deterministic tests. A simulation never executes a native query, and a missing key in the fixture is reported as an explicit error rather than as an empty machine.
