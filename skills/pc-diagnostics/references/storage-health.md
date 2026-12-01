# Drive health and storage performance

Health, performance, capacity and recognition are four separate questions about the same device. This reference covers the first two and routes the others.

## Data gate before any query

Ask whether the important data exists on a different, healthy device. A health query cannot protect anything.

Treat the drive as at risk, and stop ordinary diagnostics, when there is new mechanical noise, repeated read errors, a drive that disappears, a firmware warning or read-only condition, or physical damage. On an unstable or irreplaceable drive: do not benchmark, do not run self-tests, do not repair the filesystem and do not repeatedly reconnect. Refer to professional recovery.

On a stable, accessible drive: copy irreplaceable files to a different device first, then measure. "Read-only" describes intent, not zero risk: a device query can wake a sleeping disk, hang in a broken driver, or increment internal counters.

## Identity before counters

Record the model, capacity, firmware if exposed, the bus (NVMe, SATA, USB), whether the device is internal or in an enclosure, and which volumes map to that physical disk. A drive letter is not a device. M.2 is a form factor, not a bus. A USB bridge may hide the drive's own health reporting entirely.

If you cannot establish which device a counter belongs to, do not attribute it and do not act on it.

## Native Windows views

```powershell
Get-PhysicalDisk | Select-Object DeviceId,FriendlyName,MediaType,BusType,HealthStatus,OperationalStatus,Size
Get-PhysicalDisk -DeviceNumber 0 | Get-StorageReliabilityCounter
```

The first query needs no elevation and reports what the storage provider knows. The second commonly requires an elevated session; on a standard-user session it returns an access-denied CIM error. That outcome is `permission_denied`, not zero and not healthy.

Three rules for the output:

- A blank field is unavailable. Only a supplied zero is a reading.
- `Healthy` means no reported threshold failure, not a scan result and not a prediction.
- Do not join a disk number to a physical disk identifier without confirming the mapping.

## NVMe health fields

| Field | Meaning | Not |
| --- | --- | --- |
| Critical Warning | Independent bits: spare below threshold, temperature threshold, degraded reliability, media read-only, volatile memory backup failure | A count of failures; zero is not an all-clear |
| Available Spare and threshold | Spare blocks against the vendor threshold | Volume free space |
| Percentage Used | Vendor endurance estimate, may exceed 100 | Remaining days or failure probability |
| Composite Temperature | A device temperature reading | Necessarily the hottest sensor |
| Media and Data Integrity Errors | Unrecovered integrity errors counted by the controller | A count of bad cells or proof a file is corrupt |
| Error Information Log Entries | Lifetime error log entries | All media errors |
| Unsafe Shutdowns | Improper shutdown history | Proof of a power fault |

Decode the critical warning as separate conditions and report the raw mask alongside the decoded bits. Never compute "remaining life" as 100 minus Percentage Used without labelling it a display transformation.

## ATA SMART attributes

Normalised values are vendor-defined. The same attribute number can mean different things on different models.

| Common attribute | Growth can suggest | Caveat |
| --- | --- | --- |
| Reallocated sectors | Remapped sectors | SSD encodings differ; no universal safe count |
| Current pending sectors | Sectors awaiting resolution | Not a confirmed remap |
| Offline uncorrectable | Uncorrectable errors in offline activity | Historical counts persist |
| UDMA CRC errors | ATA link integrity | Cable, connector or controller as often as media |
| Wear or life remaining | Endurance estimate | Units and direction are model-specific |

A SMART pass means the implemented thresholds were not crossed. Drives fail without warning. When a definition is unknown for the exact model, keep the raw value and say the interpretation is unknown.

`smartctl` exit codes are a bit mask, not a simple success flag: a non-zero exit can accompany valid output. Parse defined bits and partial JSON separately from command failure.

## Performance quantities

| Quantity | Definition | Not |
| --- | --- | --- |
| Throughput | Completed bytes per second | A per-request wait time |
| IOPS | Completed requests per second, at a block size and queue depth | Comparable across workloads |
| Latency | Time per request at a named layer | A mean that hides stalls |
| Active time | Share of the interval with work | Percent of capacity or of rated speed |

Arithmetic that is safe to state: throughput = completed bytes / elapsed seconds; one hundred completed 4 KiB reads per second is about 0.39 MiB per second. A high active time with low throughput can be small random requests, paging, retries, a slow bridge or a waiting controller.

## Performance decision table

| Pattern in the slow window | Plausible explanation | Next check |
| --- | --- | --- |
| High active time, low throughput, high response time, one process | That process generates small or queued I/O | Is the work expected; compare after it completes |
| High activity, no single process, memory near the limit | Paging | Memory and commit before the disk |
| Fast then slow on a large write | Cache exhaustion or sustained-write behaviour | Repeat with small and large files, compare curves |
| Slow to one destination only | Destination, cable, port or share | One substitution on a stable, backed-up device |
| No disk activity during the freeze | Storage may not be involved | CPU, GPU, display, application |
| High active time and reported errors | Path or media concern | Stop performance work and use the health gate |

Do not disable write caching, security software, or system services to make a measurement look better.

## What not to recommend

No default `chkdsk /r`, `fsck` repair, Disk Utility First Aid, `badblocks`, vendor extended self-tests, secure erase, manual TRIM, partition edits, defragmentation on a suspect drive, firmware updates or SMART counter resets. These either modify data or add load to a device that may be failing, and none of them repairs physical media.

## Optional local collection

`scripts/collect-hardware.ps1 -Section Storage -Preview` lists the exact bounded queries. Without elevation it reports the reliability counters as `permission_denied`; with an approved elevated session it emits the counters it can read. It never runs a self-test, never writes to the device and never changes a setting.

`scripts/hardware_evidence.py normalize` produces the normalized record and report. Keep serials and paths out of shared summaries.

## Handoffs

- Capacity and cleanup: `disk-cleanup` when installed, or the site's platform guides. Health work never justifies a recursive scan of a suspect volume.
- Display, USB and device-recognition problems: the drive is not the first suspect.
- Game loading and stutter: `game-diagnostic` owns the scene and frame evidence; exchange storage observations rather than duplicating capture.
