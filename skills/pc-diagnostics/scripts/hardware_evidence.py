#!/usr/bin/env python3
"""Normalize bounded hardware evidence and compute battery capacity figures.

The collector ``collect-hardware.ps1`` emits one JSON object per section. This
module validates that object, normalizes it into a versioned record, derives the
retained-capacity figure from reported capacities, and renders a local Markdown
report. It never reads hardware itself, never writes a file unless asked, and
never turns a missing reading into zero.

Contract shared with the site calculator:

    retainedPercent = round_half_up(fullChargeCapacity / designCapacity * 100, 1)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCHEMA_VERSION = 1
KIND = "hardware"
EVIDENCE_KIND = "hardware-evidence"
SECTIONS = ("inventory", "storage", "battery", "thermal")
AVAILABILITY = ("observed", "unavailable", "unsupported", "permission_denied", "error")

UNIT_ALIASES = {"degC": "\u00b0C"}
NUMERIC_RANGES: Dict[str, Tuple[float, float]] = {
    "\u00b0C": (-60.0, 200.0),
    "percent": (0.0, 110.0),
    "bytes": (0.0, 1e16),
    "mWh": (0.0, 1e9),
    "mV": (0.0, 100000.0),
    "MHz": (0.0, 100000.0),
    "W": (0.0, 10000.0),
    "count": (0.0, 1e15),
    "hours": (0.0, 1e7),
}
REQUIRED_OBSERVATION_FIELDS = ("id", "device", "sensor", "kind", "unit", "availability", "source")
LIMITATIONS = [
    "Health and status values are provider reports, not a media scan or a failure prediction.",
    "A missing or denied reading is unavailable. It is not zero and it does not mean healthy.",
    "A retained-capacity figure is arithmetic on reported values, not a safety certificate.",
    "No universal temperature threshold is applied. Compare a reading with the exact model specification.",
]


def round_half_up(value: float, places: int) -> float:
    """Round half away from zero for positive input, matching the site contract."""
    scale = 10 ** places
    return int(value * scale + 0.5) / scale


# ---------------------------------------------------------------- calculations


def retained_percent(design_wh: float, full_charge_wh: float) -> Optional[float]:
    if not (design_wh > 0) or not (full_charge_wh > 0):
        return None
    return round_half_up((full_charge_wh / design_wh) * 100, 1)


def capacity_lost_wh(design_wh: float, full_charge_wh: float) -> Optional[float]:
    if not (design_wh > 0) or not (full_charge_wh > 0):
        return None
    return round_half_up(design_wh - full_charge_wh, 2)


def estimated_runtime_minutes(capacity_wh: float, average_draw_w: float) -> Optional[float]:
    if not (capacity_wh > 0) or not (average_draw_w > 0):
        return None
    return round_half_up((capacity_wh / average_draw_w) * 60, 0)


def describe_retained(percent: float) -> str:
    if percent >= 80:
        return "Much of the original capacity is still available. A short runtime here points to consumption."
    if percent >= 60:
        return "Clearly less energy is stored than when the battery was new."
    if percent >= 40:
        return "About half or less of the original capacity remains. Replacement is a reasonable conversation."
    return "A small fraction of the original capacity remains. Plan replacement and keep a backup."


# ------------------------------------------------------------------ validation


class EvidenceError(ValueError):
    """Raised when the supplied document cannot be normalized."""


def validate(document: Any) -> None:
    if not isinstance(document, dict):
        raise EvidenceError("Document must be a JSON object.")
    if document.get("schemaVersion") != SCHEMA_VERSION:
        raise EvidenceError(f"Unsupported schemaVersion. Expected {SCHEMA_VERSION}.")
    if document.get("kind") != KIND:
        raise EvidenceError("Document kind must be 'hardware'.")
    section = document.get("section")
    if section not in SECTIONS:
        raise EvidenceError(f"Unknown section: {section!r}.")
    observations = document.get("observations")
    if not isinstance(observations, list) or not observations:
        raise EvidenceError("observations must be a non-empty list.")
    for index, observation in enumerate(observations):
        if not isinstance(observation, dict):
            raise EvidenceError(f"Observation {index} must be an object.")
        for field in REQUIRED_OBSERVATION_FIELDS:
            if field not in observation:
                raise EvidenceError(f"Observation {index} is missing {field}.")
        if observation["availability"] not in AVAILABILITY:
            raise EvidenceError(
                f"Observation {index} has unsupported availability {observation['availability']!r}."
            )


def _clean_text(text: str) -> str:
    """Strip control characters and bound untrusted text without changing its meaning."""
    cleaned = "".join(ch for ch in str(text) if ch >= " " or ch in "\t")
    cleaned = " ".join(cleaned.split())
    return cleaned[:120]


def _escaped(text: str) -> str:
    """Escape already-cleaned text exactly once, for Markdown tables and HTML readers."""
    cleaned = "".join(ch for ch in str(text) if ch >= " " or ch in "\t")
    cleaned = cleaned.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    cleaned = cleaned.replace("|", "\\|").replace("`", "'")
    cleaned = " ".join(cleaned.split())
    return cleaned[:120]


def _numeric(value: Any, unit: str, observation_id: str) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EvidenceError(f"Observation {observation_id!r} needs a numeric value for unit {unit!r}.")
    return float(value)


# ------------------------------------------------------------------ normalize


def normalize(document: Dict[str, Any]) -> Dict[str, Any]:
    validate(document)
    observations: List[Dict[str, Any]] = []
    counts = {state: 0 for state in AVAILABILITY}
    for raw in document["observations"]:
        unit = UNIT_ALIASES.get(raw["unit"], raw["unit"])
        availability = raw["availability"]
        value = raw.get("value")
        flags: List[str] = []
        if availability != "observed":
            value = None
        if value is not None and unit in NUMERIC_RANGES:
            numeric = _numeric(value, unit, raw["id"])
            low, high = NUMERIC_RANGES[unit]
            if not low <= numeric <= high:
                flags.append("out-of-range")
            value = numeric
        counts[availability] += 1
        entry = {
            "id": _clean_text(raw["id"]),
            "device": _clean_text(raw["device"]),
            "sensor": _clean_text(raw["sensor"]),
            "kind": _clean_text(raw["kind"]),
            "unit": _clean_text(unit),
            "value": value if not isinstance(value, str) else _clean_text(value),
            "availability": availability,
            "source": _clean_text(raw["source"]),
        }
        note = raw.get("note")
        if note:
            entry["note"] = _clean_text(note)
        if flags:
            entry["flags"] = flags
        observations.append(entry)
    observations.sort(key=lambda item: (item["device"], item["sensor"], item["id"]))
    derived = _derived_capacity(observations)
    return {
        "schemaVersion": SCHEMA_VERSION,
        "kind": EVIDENCE_KIND,
        "source": {
            "section": document["section"],
            "status": document.get("status", "unavailable"),
            "capturedAtUtc": _clean_text(document.get("capturedAtUtc", "")) or None,
            "windowsBuild": document.get("windowsBuild"),
            "collectorVersion": _clean_text(document.get("collectorVersion", "")) or None,
            "elevated": document.get("elevated"),
        },
        "counts": counts,
        "observations": observations,
        "derived": derived,
        "limitations": list(LIMITATIONS),
    }


def _derived_capacity(observations: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    by_device: Dict[str, Dict[str, float]] = {}
    for observation in observations:
        if observation["availability"] != "observed":
            continue
        if observation["unit"] != "mWh":
            continue
        if observation["sensor"] not in ("designCapacity", "fullChargeCapacity"):
            continue
        value = observation["value"]
        if not isinstance(value, float):
            continue
        by_device.setdefault(observation["device"], {})[observation["sensor"]] = value
    for device, values in by_device.items():
        design = values.get("designCapacity")
        full = values.get("fullChargeCapacity")
        if design is None or full is None:
            continue
        design_wh = round_half_up(design / 1000, 3)
        full_wh = round_half_up(full / 1000, 3)
        percent = retained_percent(design_wh, full_wh)
        if percent is None:
            continue
        return {
            "device": device,
            "designCapacityWh": design_wh,
            "fullChargeCapacityWh": full_wh,
            "retainedCapacityPercent": percent,
            "capacityLostWh": capacity_lost_wh(design_wh, full_wh),
            "interpretation": describe_retained(percent),
        }
    return None


# --------------------------------------------------------------------- report


def _format_value(observation: Dict[str, Any]) -> str:
    value = observation["value"]
    if value is None:
        return "unavailable"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        text = f"{value:.6f}".rstrip("0").rstrip(".")
        return text or "0"
    if isinstance(value, int):
        return str(value)
    return _escaped(value)


def render_markdown(record: Dict[str, Any]) -> str:
    source = record["source"]
    lines = [f"# Hardware evidence: {source['section']}", ""]
    lines.append(f"- Section status: {source['status']}")
    if source.get("capturedAtUtc"):
        lines.append(f"- Captured (UTC): {source['capturedAtUtc']}")
    version = source.get("collectorVersion") or "unknown"
    build = source.get("windowsBuild") if source.get("windowsBuild") is not None else "unknown"
    elevated = {True: "yes", False: "no"}.get(source.get("elevated"), "unknown")
    lines.append(f"- Collector: {version} on Windows build {build}; elevated session: {elevated}")
    counts = record["counts"]
    summary = ", ".join(f"{state} {counts[state]}" for state in AVAILABILITY if counts[state])
    lines.append(f"- Observations: {len(record['observations'])} ({summary})")
    lines.extend(["", "## Observations", ""])
    lines.append("| Device | Sensor | Value | Unit | Availability | Source |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for observation in record["observations"]:
        value = _format_value(observation)
        if observation.get("flags"):
            value = f"{value} ({', '.join(observation['flags'])})"
        lines.append(
            "| {device} | {sensor} | {value} | {unit} | {availability} | {source} |".format(
                device=_escaped(observation["device"]), sensor=_escaped(observation["sensor"]),
                value=value, unit=_escaped(observation["unit"]),
                availability=observation["availability"], source=_escaped(observation["source"]),
            )
        )
    derived = record.get("derived")
    if derived:
        lines.extend(["", "## Derived capacity", ""])
        lines.append(f"- Device: {_escaped(derived['device'])}")
        lines.append(f"- Design capacity: {derived['designCapacityWh']} Wh")
        lines.append(f"- Full charge capacity: {derived['fullChargeCapacityWh']} Wh")
        lines.append(f"- Retained capacity: {derived['retainedCapacityPercent']}%")
        lines.append(f"- Capacity lost: {derived['capacityLostWh']} Wh")
        lines.append(f"- {derived['interpretation']}")
    lines.extend(["", "## Limits", ""])
    for limitation in record["limitations"]:
        lines.append(f"- {limitation}")
    lines.extend([
        "",
        "Use an alias for the machine and review device names before sharing. Raw collector",
        "output can contain model names and firmware versions. This report is written locally",
        "and is not a health score.",
        "",
    ])
    return "\n".join(lines)


# ------------------------------------------------------------------------ CLI


def _capacity_report(design_wh: float, full_wh: float, earlier_full_wh: Optional[float],
                     draw_w: Optional[float]) -> Dict[str, Any]:
    percent = retained_percent(design_wh, full_wh)
    if percent is None:
        raise EvidenceError("Both design and full charge capacity must be greater than zero.")
    report: Dict[str, Any] = {
        "designCapacityWh": design_wh,
        "fullChargeCapacityWh": full_wh,
        "retainedCapacityPercent": percent,
        "capacityLostWh": capacity_lost_wh(design_wh, full_wh),
        "interpretation": describe_retained(percent),
    }
    if draw_w is not None:
        report["estimatedRuntimeMinutes"] = estimated_runtime_minutes(full_wh, draw_w)
    if earlier_full_wh is not None:
        earlier = retained_percent(design_wh, earlier_full_wh)
        report["earlierRetainedPercent"] = earlier
        if earlier is not None:
            report["changePoints"] = round_half_up(percent - earlier, 1)
            report["changeWh"] = round_half_up(full_wh - earlier_full_wh, 2)
    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="hardware_evidence.py",
        description="Normalize bounded hardware evidence or compute a battery capacity figure.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    normalize_parser = subparsers.add_parser("normalize", help="Validate and normalize collector JSON.")
    normalize_parser.add_argument("--input", default="-", help="Path to collector JSON, or - for stdin.")
    normalize_parser.add_argument("--format", choices=("markdown", "json"), default="markdown")

    capacity_parser = subparsers.add_parser("capacity", help="Retained capacity from two reported figures.")
    capacity_parser.add_argument("--design", type=float, required=True, help="Design capacity in Wh.")
    capacity_parser.add_argument("--full", type=float, required=True, help="Full charge capacity in Wh.")
    capacity_parser.add_argument("--earlier-full", type=float, help="Earlier full charge capacity in Wh.")
    capacity_parser.add_argument("--draw", type=float, help="Average system draw in W for a runtime estimate.")
    capacity_parser.add_argument("--format", choices=("text", "json"), default="text")

    arguments = parser.parse_args(argv)
    try:
        if arguments.command == "capacity":
            report = _capacity_report(arguments.design, arguments.full,
                                      arguments.earlier_full, arguments.draw)
            if arguments.format == "json":
                print(json.dumps(report, indent=2, sort_keys=True))
            else:
                for key, value in report.items():
                    print(f"{key}: {value}")
            return 0

        if arguments.input == "-":
            document = json.load(sys.stdin)
        else:
            document = json.loads(Path(arguments.input).read_text(encoding="utf-8"))
        record = normalize(document)
        if arguments.format == "json":
            print(json.dumps(record, indent=2, sort_keys=True))
        else:
            print(render_markdown(record), end="")
        return 0
    except EvidenceError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except json.JSONDecodeError as error:
        print(f"error: input is not valid JSON ({error.msg})", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"error: cannot read input ({error.strerror})", file=sys.stderr)
        return 2
    except (NotImplementedError, TypeError, UnicodeDecodeError):
        print("error: unsupported input encoding", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
