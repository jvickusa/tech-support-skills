# Drive health and storage performance

Health, performance, capacity and recognition are four separate questions about the same device. This reference covers the first two and routes the others.

## Data gate before any query

Ask whether the important data exists on a different, healthy device. A health query cannot protect anything.

Treat the drive as at risk, and stop ordinary diagnostics, when there is new mechanical noise, repeated read errors, a drive that disappears, a firmware warning or read-only condition, or physical damage. On an unstable or irreplaceable drive: do not benchmark, do not run self-tests, do not repair the filesystem and do not repeatedly reconnect. Refer to professional recovery.

On a stable, accessible drive: copy irreplaceable files to a different device first, then measure. "Read-only" describes intent, not zero risk: a device query can wake a sleeping disk, hang in a broken driver, or increment internal counters.

Smoke, flame or a burning smell from the device or its enclosure is an emergency, not a data decision. Do not touch, unplug or move the machine: leave the room, call local emergency services and warn others in the building. Treat the drive as at risk only after that.

## Identity before counters

Record the model, capacity, firmware if exposed, the bus (NVMe, SATA, USB), whether the device is internal or in an enclosure, and which volumes map to that physical disk. A drive letter is not a device. M.2 is a form factor, not a bus. A USB bridge may hide the drive's own health reporting entirely.

If you cannot establish which device a counter belongs to, do not attribute it and do not act on it.

## Native Windows views

```powershell
Get-PhysicalDisk | Select-Object DeviceId,FriendlyName,SerialNumber,Model,MediaType,BusType,HealthStatus,Size
Get-PhysicalDisk -SerialNumber "<serial from the list>" | Get-StorageReliabilityCounter
```

The first query needs no elevation and reports what the storage provider knows. The second commonly requires an elevated session; on a standard-user session it returns an access-denied CIM error. That outcome is `permission_denied`, not zero and not healthy.

Select the device by a property you can confirm, such as its serial number, and pass that single object to the counter query. `-SerialNumber`, `-FriendlyName` and `-Model` are the documented selection parameters. A serial number and a friendly name supplied together must name one device, and a unique device is confirmed only from a complete inventory, never from a truncated one. `Get-PhysicalDisk` has **no documented `-DeviceNumber` parameter**, so a command built on one depends on a provider accident rather than a supported interface.

Query one identified, authorised device. Do not loop detailed counters over every attached disk: a counter query can wake a sleeping disk or block behind a failing controller.

Four rules for the output:

- A blank field is unavailable. Only a supplied zero is a reading.
- `Healthy` means no reported threshold failure, not a scan result and not a prediction.
- The provider's `DeviceId` is not the Windows disk number from `Get-Disk`. Do not join the two views without confirming the mapping.
- The provider status is not the drive's own health log. For NVMe and ATA indicators, see the route below.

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

## Reading the drive's own health on Windows

The provider status above is a threshold result. The controller's own log needs a tool that talks to the device:

- **The maker's own utility** where one exists for the exact model: Samsung Magician, Crucial Storage Executive, Western Digital Dashboard, Kingston SSD Manager, SK hynix Drive Manager, Seagate SeaTools. Use the read-only health or SMART view only. Do not start a self-test, firmware update, secure erase or optimise job to inspect health.
- **smartmontools** (`smartctl`), which reads both NVMe and ATA. Install the Windows build, then identify the device before querying it:

```powershell
smartctl --scan
smartctl -a /dev/sda
smartctl -x /dev/nvme0
```

`--scan` prints each device path with a guessed type. On Windows `/dev/sda` is an alias for `\\.\PhysicalDrive0`, and NVMe devices appear as `/dev/nvme0` and similar; use the path for the reader's own drive. `-a` reads identity, health, attributes and the error log, and `-x` adds extended logs. Neither runs a test. `-t short` and `-t long` are the self-test flags, and they are what to avoid on a suspect device. ATA pass-through usually needs an elevated shell; an access-denied result is a permission boundary, not a health reading.

`smartctl`'s exit status is a bit mask, so a non-zero exit can carry valid output. Keep "command failed" and "drive reported a condition" separate.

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

`scripts/collect-hardware.ps1 -Section Storage -Preview` lists the exact bounded queries, the time budget and the device caps. It lists device identity only; detailed counters are read only for the one device confirmed by `-DiskSerialNumber`, `-DiskFriendlyName`, or both together, so an unqualified run reports the counters as `unavailable` with a note explaining the missing selection. A truncated inventory or a conflicting pair of selection values reads no counters. Without elevation the counters come back `permission_denied`; with an approved elevated session it emits the counters it can read. It never runs a self-test, never writes to the device and never changes a setting.

`scripts/hardware_evidence.py normalize` produces the normalized record and report. Keep serials and paths out of shared summaries.

## Handoffs

- Capacity and cleanup: `disk-cleanup` when installed, or the site's platform guides. Health work never justifies a recursive scan of a suspect volume.
- Display, USB and device-recognition problems: the drive is not the first suspect.
- Game loading and stutter: `game-diagnostic` owns the scene and frame evidence; exchange storage observations rather than duplicating capture.
