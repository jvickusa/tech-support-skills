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
