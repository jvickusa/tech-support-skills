# Local reports

Use the [Markdown](../assets/report.md) or [HTML](../assets/report.html) template. Keep the report local until the user separately approves sharing. Default to a share-safe aggregate with plain labels such as “affected volume” and “reviewed app.” Replace computer names, drive letters, volume labels and mount points with those plain labels. Drop paths, filenames, usernames, identifiers, raw logs, timestamps that identify a person, tokens and snapshot JSON. Check the finished report for those fields, including headings and table cells, before asking the user to review the remaining text and attachments.

Fill text slots only. For HTML use text insertion or escape ampersands, angle brackets and both quote characters. Add no event handlers, scripts, embeds, external resources or URL interpolation. For Markdown keep the headings and fixed labels, escape markup and neutralize links in untrusted text. Never paste raw filesystem names or imported markup into either template. Open the result offline and check the rendered text before sharing.

The [fictional Markdown](../assets/report-example.md) and [offline HTML](../assets/report-example.html) show the separation between estimate, outcome and observed delta.

## Storage accounting worksheet

Use the existing report slots. For each reading record scope, tool, metric, time and omissions. Use whole bytes when available. One GB is 1,000,000,000 bytes and one GiB is 1,073,741,824 bytes. Mark missing readings unavailable. Keep raw paths and identifiers out of the reviewed report.

- **Baseline and coverage:** Record the host volume free bytes, how much total free space the task needs, logical size, reported allocation and its scope, and virtual capacity if relevant. Note whether a tool counts aliases or verified unique identities. Keep any guest or Docker readings in a separate layer.
- **Candidate:** Record the owner, classification, one proposed action, recovery and an evidence-based estimate or unknown. Leave overlapping estimates separate.
- **Outcome and verification:** Record approval and what actually happened. Compute observed change as after minus before only for the same host volume and free-space metric. Preserve a negative result. Shortfall is the greater of required total minus free bytes and zero, separately for the baseline and any matched follow-up. Keep both calculations unavailable where inputs are missing. Note concurrent writes and whether the original task worked.

Illustrative figures in decimal GB: a virtual disk has 64 GB capacity and 12 GB logical length with 4 GB reported host allocation. Host free space goes from 3 GB to 5.5 GB against a 6 GB requirement. The observed change is +2.5 GB and the remaining shortfall is 0.5 GB. A 4 GB recovery estimate remains an estimate.

## Calculate from local observations

From the installed skill directory, run `python scripts/storage.py account` with one UTF-8 JSON object on stdin. In PowerShell use `Get-Content -Raw .\account.json | python scripts/storage.py account` for a local evidence file you prepared. On macOS or Linux use `python3 scripts/storage.py account < account.json`. Only the WSL or Windows host volume belongs in this comparison when the blocked write is on the host. Use separate records for separate layers.

```json
{
  "schema_version": 1,
  "before": {
    "platform": "windows",
    "source": "illustrative",
    "observed_at": "2026-11-30T10:00:00Z",
    "volume_id": "example",
    "scope_id": "whole-volume",
    "metric": "filesystem-total-free",
    "capacity": null,
    "free": "3 GB",
    "limitations": ["illustrative"]
  },
  "after": null,
  "required": "6 GB",
  "estimate": null
}
```

Use the [Windows collector’s output](windows.md) directly as an observation, or set `source` to `manual` and `platform` to `windows`, `linux` or `macos`. Use the same local volume alias, scope, tool and metric for both observations. For manual observations use `filesystem-total-free` or `filesystem-available` only when the tool identifies that counter. Use `windows-storage-size-remaining` for Windows Storage provider readings. For manual input, give each scope and tool pairing its own `scope_id`. Record the actual tool and any omissions in the local report. Use UTC timestamps ending in `Z`, private simple aliases and short lowercase limitation codes. Keep collector observations from different computers separate. Set unknown numeric fields and a missing follow-up to `null`.

Inputs accept whole bytes as strings or decimal KB–TB and binary KiB–TiB with up to six decimal places. The calculation rounds to the nearest byte, half up. Rounded source readings stay approximate. The JSON result supplies exact decimal byte strings, signed net change, and separate capacity change, shortfalls and estimate. A different volume, platform, scope, metric or source, or a non-later follow-up, returns unavailable. Copy only reviewed aggregate fields. Keep original observation limitations in your notes. This command calculates from supplied evidence. It performs no live collection and cannot verify origin or attribute change to an action.

In PowerShell, if both collector calls succeeded and you parsed their JSON into `$before` and `$after`, combine the observations without writing a file. Replace the illustrative requirement with the task’s actual total or `$null`.

```powershell
@{schema_version=1; before=$before; after=$after; required='6 GB'; estimate=$null} |
    ConvertTo-Json -Depth 4 -Compress |
    python scripts/storage.py account
```
