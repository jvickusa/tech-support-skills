# Offline frame analysis

Use the optional Python 3.10+ script on one local normalized stream. It reads only the selected file and writes to stdout. It runs without a game, an agent-side capture, network access or extra packages. Confirm the file and provenance with the user before reading it. Any external sharing needs separate review.

```sh
python scripts/frame-analysis.py inspect frames.json
python scripts/frame-analysis.py summarize frames.json --target-fps 60
python scripts/frame-analysis.py summarize frames.json --target-fps 60 --json
```

Run from the installed skill directory or use the full script path. An argument or file error returns status 2, with a message on stderr. A readable supported file with no usable intervals returns an unavailable summary. Target FPS is optional. With no target, budget comparisons remain unavailable.

The input is a UTF-8 JSON file up to 2 MiB and 60,000 intervals. This synthetic input is complete:

```json
{
  "format": "frame-intervals-v1",
  "unit": "ms",
  "intervalKind": "cpu-start",
  "frameKind": "application",
  "evidence": "synthetic",
  "intervals": [12, 12, 48, null, 12]
}
```

Use one already-verified process, swap chain and interval stream. Interval kind is `cpu-start`, `present` or `displayed`; frame kind is `application`, `generated` or `unknown`. Set evidence to `provided` for user-supplied data. The script validates the declared shape and cannot confirm the capture provenance. Preserve order and use one entry per frame interval in milliseconds. Use `null` for missing values. Nonpositive or unrepresentable intervals are counted as excluded. Sampled overlay readings, FPS values, timestamps and GUI or console CSV files require their own verified interpretation.

A compatible local analyzer can export this object, or prepare it from only the verified interval column of a known export. Keep the raw capture, acquisition tool/version, clocks, window, frame-generation state and exclusions in the local run record. The JSON carries no timestamp or stream identifiers and cannot establish alignment or continuity. If Python or supported samples are unavailable, keep the vendor metrics under their original names or record the scene and observed hitch locally.

For the optimizer handoff, include the separate run ID, scene, warm-up, power, target, stream and version notes alongside the output. Compare matching definitions and conditions. Preserve the baseline variation and quality trade-off. Use the [existing report](report.md) for interpretation and share-safe review.
