# Timestamped network observations

Record the affected app, exact symptom, connection type, selected route and workload in a private note. Note when the symptom starts and ends, with local UTC offset. Check a second device or unrelated app during the same event when possible. Use checks after recovery as a separate baseline. A command's start and end bound the check. Individual replies may lack timestamps.

## Optional collector and offline parser

With Python 3.10+, from the installed skill directory:

```text
python scripts/collect.py --gateway YOUR_SELECTED_GATEWAY --target AUTHORIZED_TARGET --count 20 --dry-run
python scripts/collect.py --gateway YOUR_SELECTED_GATEWAY --target AUTHORIZED_TARGET --count 20 --observations incident.jsonl
python scripts/observations.py incident.jsonl
python scripts/observations.py assets/observations-example.jsonl
```

Replace the uppercase arguments. The collector uses sequential, bounded native commands. DNS and TCP follow if you specify a target. It prints a private raw report and optionally writes a new local JSONL file. Press Ctrl+C to cancel and retain available windows. Use a new filename per run. Compare `--phase idle`, `--phase load` and `--phase recovery` runs only under stable conditions with matched targets, route and settings. If a phase changes during capture, use `unknown` and note the transition time. See [matched comparisons](comparisons.md).

Use two separately started finite terminals for overlapping gateway and remote comparisons. Record each start and end independently. A sequential collector run shows what each command recorded in its own window. Avoid background monitoring or active tests during important calls unless approved.

## JSONL versions 1 and 2

The collector writes v2. Each v2 row requires one evidence classification. Legacy v1 has no classification field. Reports label those rows unknown without inferring their origin, even if adjacent rows declare provenance. Counts and reply statistics keep provenance groups separate. A declaration identifies the source claimed by the producer and cannot authenticate timestamps or attest to a real incident.

UTF-8, one JSON object per line. Limits are 2,000,000 bytes, 4,000 observations and 1,024 bytes per line. Blank lines count toward the line cap. Every row has these fields.

| Field | Meaning |
| --- | --- |
| `v` | Integer 2 for new records. Legacy integer 1 is accepted |
| `evidence` | Required in v2. Use `collected` for producer observations, `user-provided` for manual records, or `synthetic` for invented data. Omit in v1 |
| `run` | 32 lowercase hexadecimal characters identifying one capture |
| `seq` | Integer 1–4000, unique per run. Assign by observation start order. Holes carry no inferred status |
| `kind` | `window`, `probe` or `event` |
| `at` | Actual observation start or event time. ISO 8601 with seconds, optional milliseconds and explicit offset |
| `phase` | `idle`, `load`, `recovery` or `unknown` |

- **Window** adds `series` (`gateway-icmp`, `remote-icmp`, `system-dns`, `tcp-443`, `trace`, `local-inspection`), `end` (wall timestamp), `elapsed_ms` (monotonic duration), `status` (`ok`, `error`, `timeout`, `unavailable`, `cancelled`) and Boolean `truncated`. Status describes command execution. A process timeout supplies no echo deadline count.
- **Probe** adds `role` (`gateway`, `remote`), integer IP `family` (4 or 6), integer `segment` (1–4000), integer `deadline_ms` (1–2000), `outcome` (`reply`, `deadline`, `unreachable`, `unavailable`, `cancelled`) and `rtt_ms` (finite nonnegative milliseconds up to the deadline for a timely matching reply, otherwise null). A deadline requires confirmed send and expiry without a matching reply. Use unavailable for unresolved status. Start a segment on target, route, cadence or clock continuity changes. Each role has at most one target per segment. The collector supplies windows. Probe rows require a timing source with confirmed per-attempt outcomes.
- **Event** adds `event`, one of `symptom-start`, `symptom-end`, `association-ended`, `association-restored`, `route-changed`, `workload-start`, `workload-stop`, `clock-gap`. Keep narrative separately.

The parser normalizes timestamps to UTC, validates the field allowlist and flags ordering and clock discrepancies. Keep clock uncertainty and cross-device alignment in private notes. The normalized JSON is the offline U06 timeline input. Keep gaps visible. An exported run contains the observed rows, including available partial data after cancellation. Its row count cannot establish that a full plan completed. The parser estimates no outage duration or loss percentage. Its illustrative fixture exercises both windows and point observations with invented values. Point summaries use reply-only min, median and max, and nearest-rank p95 with at least 20 replies.

## Report an incident

Use the local [report template](../assets/report.md). Include representative time windows, offset, recurrence, conditions, affected devices, actual wired path and whether gateway, remote service and DNS checks overlapped the symptom. Include what worked, recovered or stayed unknown. Ask support to check WAN sessions, line or modem/ONT events and access congestion for those times. Use the official channel for account details. Keep raw terminal output, private hostnames, service URLs, addresses, SSIDs, access-point IDs and WLAN reports local. Review timestamps and patterns before sharing.

For the U16 support handoff, use `python scripts/observations.py incident.jsonl --support-run RUN_ID` with a run ID from the JSON. It creates a Markdown excerpt for one run of up to 40 observations using the same validated data as U06. Paste the excerpt into the report's evidence section after review. Read the raw check locally to add what the command actually found. A successful command exit alone says little about the app.

Research handoff: [congestion](https://github.com/jvickusa/crap-internet/blob/a332470f33bed73c667cedbd63d92cdf78890261/docs/editorial/network-congestion/research.md), [intermittent diagnostics](https://github.com/jvickusa/crap-internet/blob/a332470f33bed73c667cedbd63d92cdf78890261/docs/editorial/intermittent-network-diagnostics/research.md), [Wi-Fi and mesh](https://github.com/jvickusa/crap-internet/blob/a332470f33bed73c667cedbd63d92cdf78890261/docs/editorial/wifi-coverage-mesh/research.md), [DNS and VPN](https://github.com/jvickusa/crap-internet/blob/a332470f33bed73c667cedbd63d92cdf78890261/docs/editorial/dns-vpn-connectivity/research.md).
