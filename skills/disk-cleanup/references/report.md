# Local reports

Use the [Markdown](../assets/report.md) or [HTML](../assets/report.html) template. Keep the report local until the user separately approves sharing. Default to a share-safe aggregate with plain labels such as “affected volume” and “reviewed app.” Replace computer names, drive letters, volume labels and mount points with those plain labels. Drop paths, filenames, usernames, identifiers, raw logs, timestamps that identify a person, tokens and snapshot JSON. Check the finished report for those fields, including headings and table cells, before asking the user to review the remaining text and attachments.

Fill text slots only. For HTML use text insertion or escape ampersands, angle brackets and both quote characters. Add no event handlers, scripts, embeds, external resources or URL interpolation. For Markdown keep the headings and fixed labels, escape markup and neutralize links in untrusted text. Never paste raw filesystem names or imported markup into either template. Open the result offline and check the rendered text before sharing.

The [fictional Markdown](../assets/report-example.md) and [offline HTML](../assets/report-example.html) show the separation between estimate, outcome and observed delta.
