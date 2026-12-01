# Collect a bounded incident window

Use the [manual timeline](incidents.md) first. Run the optional adapter locally on the affected Windows 11 PC in Windows PowerShell 5.1 or PowerShell 7. Keep alternate admin-only channels outside scope. Preview the actual window and profile, then obtain consent before collecting. Use the user's offset at the incident (including daylight-saving time), or UTC. Enter separate endpoints if the offset changed. If an ambiguous local time cannot be resolved, record the uncertainty and ask before using a broader window.

Illustrative command from the skill directory. Substitute both endpoints for the incident. Run without `-Preview` only after consent:

```powershell
.\scripts\collect-events.ps1 -Start '2026-01-15T14:25:00-06:00' -End '2026-01-15T14:40:00-06:00' -Profile Restart -Preview
```

- **Startup:** lifecycle, Diagnostics-Performance boot summary, updates, sleep/wake.
- **Restart:** lifecycle, system failures, updates, sleep/wake.
- **App:** application crashes, hangs and WER, system failures and updates.
- **General:** all six groups when symptom scope is unclear.

The adapter uses fixed channel/provider/ID predicates and inclusive UTC endpoints, with a maximum 24-hour window and no implicit scan. Each group keeps the latest 40 matches and checks for a 41st to detect truncation. If capped, rerun a smaller approved window. Keep the original coverage note. The capture runner stops its own local child at the 30-second deadline or on interruption and can retain streamed rows on timeout or query error. A Ctrl+C interruption may stop the parent before it writes JSON. Logs are neither enabled nor changed. No elevation, execution-policy bypass, network or file writes. Fall back to the readable native UI if collection is blocked. Use the public command above. `-CollectWorker` is an internal child-process mode. The parent starts it, enforces the deadline and cancellation, and turns streamed rows into the final JSON.

Schema 1 JSON contains the actual UTC query window and collection time, per-group coverage, outer termination and selected records. Sort order is logged time, channel, record ID, provider, then event ID. Use record IDs locally and leave likely related records intact. Correlate with the separately recorded user observation and boot/recovery action. No correlation or fault is automatically assigned.

- Coverage `observed` is a completed matching query. `no-matches` means the query returned no rows. `partial` means one or more rows could not be normalized. `capped` means the newest rows were retained up to the limit. `dropped` is the number of inspected rows the adapter could not admit (excluding the extra cap probe).
- `missing-channel`, `disabled-channel`, `access-denied`, `query-error` and `incomplete` describe different gaps. `incomplete` has no terminal coverage row. A query error or incomplete query can still contain earlier rows. Unselected groups have no coverage row. No-matches and missing evidence cannot rule out an incident.
- `metadata-only` means the tuple/version has no payload parser. `fieldStatus` can also be `observed`, `partial` or `unavailable`. Null or absent fields stay unknown. Event 41's parsed decimal zero is preserved. System WER 1001 v1 exposes a leading hex bugcheck code when the supported named field matches. Event 100 v1/v2 exposes its named BootTime in milliseconds, confirmed from installed provider descriptions on the validated build. Other boot phase fields stay in the native log. WER report types use a small allowlist. No WER paths, report IDs, raw payloads, event messages, device IDs or dump contents appear in stdout. Keep stdout private until reviewed.

## Match a selected application record locally

1. From the App profile output, note the Application channel, provider, event ID, logged UTC time and `recordId` of a candidate. Open **Event Viewer → Windows Logs → Application**. Filter to the corresponding local time window and event ID.
2. Select a candidate and open **Details → XML View**. Verify `System/Channel`, `System/Provider`, `System/EventID` and `System/EventRecordID` against the collector row. Compare the UTC time in `System/TimeCreated`. If the record is gone or the identity differs, leave the match unconfirmed.
3. Review the selected record's application name and version in **EventData** or **General**, where available. Compare them with the affected app and version. WER detail can use different fields by report type. Leave attribution unknown when the app is missing, ambiguous or different. Timestamp proximity alone cannot establish app ownership. Record a reviewed app alias and match status. Keep full paths, arguments, usernames, report IDs, raw messages and dumps local.

See [Get-WinEvent](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.diagnostics/get-winevent?view=powershell-5.1) for the native query surface. Record the adapter's coverage in the existing [report](report.md).
