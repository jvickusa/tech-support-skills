#!/usr/bin/env python3
"""Validate and summarize network-observation JSONL offline."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from io import BytesIO
import json
import math
from pathlib import Path
import re
from statistics import median

MAX_BYTES = 2_000_000
MAX_ROWS = 4_000
MAX_LINE = 1_024
PHASES = {"unknown", "idle", "load", "recovery"}
EVIDENCE = {"synthetic", "collected", "user-provided"}
WINDOWS = {
    "gateway-icmp", "remote-icmp", "system-dns", "tcp-443", "trace", "local-inspection"
}
OUTCOMES = {"reply", "deadline", "unreachable", "unavailable", "cancelled"}
EVENTS = {
    "symptom-start", "symptom-end", "association-ended", "association-restored",
    "route-changed", "workload-start", "workload-stop", "clock-gap"
}


def instant(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.[0-9]{1,3})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])", value
    ):
        raise ValueError("expected timestamp with UTC offset and at most milliseconds")
    # Python 3.10 accepts three fractional digits; pad shorter input exactly.
    value = re.sub(r"\.([0-9]{1,3})", lambda match: "." + match[1].ljust(3, "0"), value)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.astimezone(timezone.utc)


def fields(row, names):
    if row.keys() != names:
        raise ValueError("unexpected or missing fields")


def label(value, choices):
    if not isinstance(value, str) or value not in choices:
        raise ValueError("unsupported label")


def number(value, low, high):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError("number out of range")


def parse_row(row):
    if not isinstance(row, dict) or type(row.get("v")) is not int or row["v"] not in (1, 2):
        raise ValueError("expected a supported version")
    kind = row.get("kind")
    label(kind, {"window", "probe", "event"})
    base = {"v", "run", "seq", "kind", "at", "phase"}
    if row["v"] == 2:
        base.add("evidence")
        label(row.get("evidence"), EVIDENCE)
    if not isinstance(row.get("run"), str) or not re.fullmatch(r"[0-9a-f]{32}", row["run"]):
        raise ValueError("run must be a 32-character lowercase hex ID")
    if type(row.get("seq")) is not int or not 1 <= row["seq"] <= MAX_ROWS:
        raise ValueError("invalid sequence")
    label(row.get("phase"), PHASES)
    start = instant(row.get("at"))
    if kind == "window":
        fields(row, base | {"series", "end", "elapsed_ms", "status", "truncated"})
        label(row["series"], WINDOWS)
        label(row["status"], {"ok", "error", "timeout", "unavailable", "cancelled"})
        number(row["elapsed_ms"], 0, 3_600_000)
        if type(row["truncated"]) is not bool:
            raise ValueError("invalid truncation flag")
        row["end"] = instant(row["end"]).isoformat(timespec="milliseconds")
    elif kind == "event":
        fields(row, base | {"event"})
        label(row["event"], EVENTS)
    else:
        fields(row, base | {"role", "family", "segment", "deadline_ms", "outcome", "rtt_ms"})
        label(row["role"], {"gateway", "remote"})
        if any(type(row[key]) is not int for key in ("family", "segment", "deadline_ms")):
            raise ValueError("family, segment and deadline must be integers")
        if row["family"] not in (4, 6):
            raise ValueError("IP family must be 4 or 6")
        number(row["segment"], 1, MAX_ROWS)
        number(row["deadline_ms"], 1, 2_000)
        label(row["outcome"], OUTCOMES)
        if row["outcome"] == "reply":
            number(row["rtt_ms"], 0, row["deadline_ms"])
        elif row["rtt_ms"] is not None:
            raise ValueError("only timely replies carry RTT")
    row["at"] = start.isoformat(timespec="milliseconds")
    return row


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def parse(data):
    if len(data) > MAX_BYTES:
        raise ValueError("input exceeds byte limit")
    rows, seen = [], set()
    for line_number, line in enumerate(BytesIO(data), 1):
        line = line.removesuffix(b"\n").removesuffix(b"\r")
        if line_number > MAX_ROWS or len(line) > MAX_LINE:
            raise ValueError(f"line {line_number}: input exceeds line limit")
        if not line.strip():
            continue
        try:
            row = parse_row(json.loads(line.decode("utf-8"), object_pairs_hook=unique_object))
            key = (row["run"], row["seq"])
            if key in seen:
                raise ValueError("duplicate run and sequence")
            seen.add(key)
            rows.append(row)
        except (ValueError, OverflowError, RecursionError) as error:
            # Avoid echoing private or untrusted input in a user-facing error.
            reason = "invalid JSON or UTF-8" if isinstance(error, (json.JSONDecodeError, UnicodeError)) else "invalid observation"
            raise ValueError(f"line {line_number}: {reason}") from error
    if not rows:
        raise ValueError("expected 1–4000 observations")
    return rows


def summarize(rows):
    groups = defaultdict(list)
    windows = Counter()
    flags = []
    previous = {}
    evidence_counts = Counter(row.get("evidence", "unknown") for row in rows)
    for row in rows:
        if row["run"] in previous and row["seq"] < previous[row["run"]]:
            flags.append({"run": row["run"], "seq": row["seq"], "issue": "input_out_of_order"})
        previous[row["run"]] = row["seq"]
    previous.clear()
    for row in sorted(rows, key=lambda record: (record["run"], record["seq"])):
        prior_at = previous.get(row["run"])
        if prior_at and row["at"] < prior_at:
            flags.append({"run": row["run"], "seq": row["seq"], "issue": "wall_clock_backwards"})
        previous[row["run"]] = row["at"]
        if row["kind"] == "window":
            windows[row["status"]] += 1
            wall_ms = (instant(row["end"]) - instant(row["at"])).total_seconds() * 1000
            if wall_ms < 0 or abs(wall_ms - row["elapsed_ms"]) > 1000:
                flags.append({"run": row["run"], "seq": row["seq"], "issue": "window_clock_mismatch"})
        elif row["kind"] == "probe":
            key = (*[row[field] for field in ("run", "role", "family", "segment", "phase", "deadline_ms")],
                   row.get("evidence", "unknown"))
            groups[key].append(row)
    series = []
    for key, samples in sorted(groups.items()):
        counts = {outcome: 0 for outcome in sorted(OUTCOMES)}
        counts.update(Counter(row["outcome"] for row in samples))
        rtts = sorted(row["rtt_ms"] for row in samples if row["outcome"] == "reply")
        series.append({
            **dict(zip(("run", "role", "family", "segment", "phase", "deadline_ms", "evidence"), key)),
            "outcomes": counts, "rtt_count": len(rtts),
            "median_ms": median(rtts) if rtts else None,
            "p95_ms": rtts[math.ceil(.95 * len(rtts)) - 1] if len(rtts) >= 20 else None,
            "min_ms": rtts[0] if rtts else None, "max_ms": rtts[-1] if rtts else None,
        })
    return {"v": 2, "rows": rows, "evidence_counts": dict(evidence_counts),
            "window_status_counts": dict(windows), "probe_series": series,
            "timeline_flags": flags}


def support_excerpt(result):
    labels = {"synthetic": "SYNTHETIC (illustrative only)", "unknown": "UNKNOWN (legacy provenance)",
              "collected": "Collected (declared)", "user-provided": "User-provided (declared)"}
    lines = [
        "Evidence: " + "; ".join(f"{labels[key]} ({count})"
                                for key, count in sorted(result["evidence_counts"].items())),
        "Review times before sharing. Command status describes execution. Include app symptoms and controls separately.",
    ]
    timeline = sorted((row for row in result["rows"] if row["kind"] != "probe"),
                      key=lambda row: row["seq"])
    if timeline:
        lines += ["", "### Observed windows and events (UTC)", "",
                  "| When | Observation | Status | Evidence |", "| --- | --- | --- | --- |"]
    for row in timeline:
        evidence = labels[row.get("evidence", "unknown")]
        if row["kind"] == "window":
            suffix = ", output truncated" if row["truncated"] else ""
            lines.append(f"| {row['at']} to {row['end']} | {row['series']} ({row['phase']}) | {row['status']}{suffix} | {evidence} |")
        else:
            lines.append(f"| {row['at']} | {row['event']} ({row['phase']}) | Recorded marker | {evidence} |")
    if result["probe_series"]:
        lines += ["", "### ICMP echo observations", ""]
        for series in result["probe_series"]:
            counts = ", ".join(f"{status} {count}" for status, count in series["outcomes"].items() if count)
            summary = f"median {series['median_ms']} ms" if series["rtt_count"] else "RTT unavailable"
            lines.append(f"- {series['role']} IPv{series['family']}, segment {series['segment']}, "
                         f"{series['phase']}, deadline {series['deadline_ms']} ms: {counts}. {summary}. "
                         f"{labels[series['evidence']]}.")
    if result["timeline_flags"]:
        lines += ["", "Timestamp or order discrepancies are present. Verify incident timing against the original notes."]
    return "\n".join(lines)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("file", type=Path, help="Private local observation JSONL file")
    cli.add_argument("--support-run", metavar="RUN_ID",
                     help="Print a Markdown excerpt to review for one run (up to 40 rows)")
    args = cli.parse_args()
    try:
        if not args.file.is_file():
            raise ValueError("expected a regular file")
        with args.file.open("rb") as source:
            rows = parse(source.read(MAX_BYTES + 1))
        if args.support_run:
            rows = [row for row in rows if row["run"] == args.support_run]
            if not 1 <= len(rows) <= 40:
                raise ValueError("support excerpt requires a run with 1–40 rows")
        result = summarize(rows)
    except OSError:
        cli.exit(2, "Cannot read observation file.\n")
    except ValueError as error:
        cli.exit(2, f"{error}\n")
    print(support_excerpt(result) if args.support_run else json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
