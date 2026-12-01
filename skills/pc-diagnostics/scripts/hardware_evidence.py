#!/usr/bin/env python3
"""Normalize bounded hardware evidence and compute battery capacity figures.

The collector ``collect-hardware.ps1`` emits one JSON object per section. This
module validates that object, normalizes it into a versioned record, derives
per-device retained-capacity figures from reported capacities, and renders a
local Markdown report. It never reads hardware itself, never writes a file
unless asked, and never turns a missing reading into zero.

Contract shared with the site calculator, pinned by ``tests/fixtures/battery-capacity-golden.json``:

    retainedPercent        = round_half_away_from_zero(fullChargeCapacity / designCapacity * 100, 1)
    capacityLostWh         = round_half_away_from_zero(designCapacity - fullChargeCapacity, 2)
    estimatedRuntimeMinutes = round_half_away_from_zero(capacityWh / drawW * 60, 0)

Rounding is half away from zero, so negative differences round away from zero
too: -4.605 Wh becomes -4.61 Wh, never -4.60 Wh. Both implementations run the
same steps on the same double, so a tie that only appears after a calculation
resolves identically in each.

An earlier reading is compared only when the caller confirms it came from the
same battery. A matching design figure is not battery identity: two packs of the
same model carry it.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCHEMA_VERSION = 1
KIND = "hardware"
EVIDENCE_KIND = "hardware-evidence"
SECTIONS = ("inventory", "storage", "battery", "thermal")
AVAILABILITY = ("observed", "unavailable", "unsupported", "permission_denied", "error")
EVIDENCE_SOURCES = ("collected", "synthetic", "supplied")

MAX_INPUT_BYTES = 512 * 1024
MAX_OBSERVATIONS = 512
MAX_ID_LENGTH = 80
MAX_TEXT_LENGTH = 120
MAX_NOTE_LENGTH = 240
MAX_UNIT_LENGTH = 16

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
TEXT_FIELDS = ("id", "device", "sensor", "kind", "unit", "source")
CAPACITY_SENSORS = ("designCapacity", "fullChargeCapacity")
# Identity fields that stay local. The shareable record carries a per-device alias.
SENSITIVE_SENSORS = ("serial",)
MARKDOWN_ESCAPES = (
    ("\\", "\\\\"), ("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"),
    ("|", "\\|"), ("`", "'"), ("[", "\\["), ("]", "\\]"),
    ("(", "\\("), (")", "\\)"), ("#", "\\#"),
)
LIMITATIONS = [
    "Health and status values are provider reports, not a media scan or a failure prediction.",
    "A missing or denied reading is unavailable. It is not zero and it does not mean healthy.",
    "A retained-capacity figure is arithmetic on reported values. It is not a safety certificate, "
    "a failure probability or a replacement threshold.",
    "No universal temperature threshold is applied. Compare a reading with the exact model specification.",
    "Raw collector output can contain model names, firmware versions and machine identifiers. "
    "Review it before sharing.",
]


def round_half_away_from_zero(value: float, places: int) -> Optional[float]:
    """Round with ties away from zero, matching the site calculator step for step.

    Scale, settle binary noise below nine decimals, then round the magnitude.
    Both implementations run exactly these steps on the same double, so a tie
    produced by a calculation resolves the same way in each.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    numeric = float(value)
    if not math.isfinite(numeric):
        return None
    scale = 10 ** places
    scaled = numeric * scale
    settled = scaled if abs(scaled) >= 1e15 else float(f"{scaled:.9f}")
    magnitude = math.floor(abs(settled) + 0.5)
    rounded = -magnitude if settled < 0 else magnitude
    result = float(rounded) / scale
    return 0.0 if result == 0 else result


# ---------------------------------------------------------------- calculations


def retained_percent(design_wh: float, full_charge_wh: float) -> Optional[float]:
    if not _positive(design_wh) or not _positive(full_charge_wh):
        return None
    return round_half_away_from_zero((full_charge_wh / design_wh) * 100, 1)


def capacity_lost_wh(design_wh: float, full_charge_wh: float) -> Optional[float]:
    if not _positive(design_wh) or not _positive(full_charge_wh):
        return None
    return round_half_away_from_zero(design_wh - full_charge_wh, 2)


def estimated_runtime_minutes(capacity_wh: float, average_draw_w: float) -> Optional[float]:
    if not _positive(capacity_wh) or not _positive(average_draw_w):
        return None
    return round_half_away_from_zero((capacity_wh / average_draw_w) * 60, 0)


def _positive(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value > 0
    )


def compare_readings(earlier_design_wh: float, earlier_full_wh: float,
                     later_design_wh: float, later_full_wh: float,
                     same_battery: bool = False) -> Dict[str, Any]:
    """Compare two readings only when they are comparable and confirmed.

    A delta needs all three: a usable figure in each reading, an explicit
    confirmation that both came from one battery, and a matching design figure.
    """
    earlier = retained_percent(earlier_design_wh, earlier_full_wh)
    later = retained_percent(later_design_wh, later_full_wh)
    comparison: Dict[str, Any] = {
        "earlierRetainedPercent": earlier,
        "laterRetainedPercent": later,
        "comparable": False,
    }
    if earlier is None or later is None:
        comparison["reason"] = "missing-figure"
        return comparison
    if not same_battery:
        comparison["reason"] = "not-confirmed"
        return comparison
    if round_half_away_from_zero(earlier_design_wh, 3) != round_half_away_from_zero(later_design_wh, 3):
        comparison["reason"] = "design-changed"
        return comparison
    comparison["comparable"] = True
    comparison["changePoints"] = round_half_away_from_zero(later - earlier, 1)
    comparison["changeWh"] = round_half_away_from_zero(later_full_wh - earlier_full_wh, 2)
    return comparison


# ------------------------------------------------------------------ validation


class EvidenceError(ValueError):
    """Raised when the supplied document cannot be normalized."""


def _reject_duplicate_keys(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise EvidenceError(f"Duplicate JSON key {key!r}; keeping the last one would hide data.")
        result[key] = value
    return result


def _reject_constant(name: str) -> Any:
    raise EvidenceError(f"Non-finite number {name} is not valid evidence.")


def load_document(text: str) -> Any:
    """Parse JSON with duplicate-key and non-finite rejection, bounded before parsing."""
    if len(text.encode("utf-8")) > MAX_INPUT_BYTES:
        raise EvidenceError(f"Input exceeds {MAX_INPUT_BYTES} bytes.")
    try:
        return json.loads(text, object_pairs_hook=_reject_duplicate_keys, parse_constant=_reject_constant)
    except json.JSONDecodeError as error:
        raise EvidenceError(f"input is not valid JSON ({error.msg})") from error


def _require_text(observation: Dict[str, Any], field: str, index: int, limit: int) -> str:
    if field not in observation:
        raise EvidenceError(f"Observation {index} is missing {field}.")
    value = observation[field]
    if not isinstance(value, str):
        raise EvidenceError(f"Observation {index} field {field} must be a string.")
    if not value.strip():
        raise EvidenceError(f"Observation {index} field {field} must not be empty.")
    if len(value) > limit:
        raise EvidenceError(f"Observation {index} field {field} exceeds {limit} characters.")
    return value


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
    status = document.get("status")
    if status is not None and status not in AVAILABILITY + ("partial", "timeout"):
        raise EvidenceError(f"Unsupported status: {status!r}.")
    origin = document.get("evidenceSource")
    if origin is not None and origin not in EVIDENCE_SOURCES:
        raise EvidenceError(f"Unsupported evidenceSource: {origin!r}.")
    captured = document.get("capturedAtUtc")
    if captured is not None and (not isinstance(captured, str) or len(captured) > 64):
        raise EvidenceError("capturedAtUtc must be a string of at most 64 characters.")
    build = document.get("windowsBuild")
    if build is not None and (isinstance(build, bool) or not isinstance(build, int)):
        raise EvidenceError("windowsBuild must be an integer.")
    version = document.get("collectorVersion")
    if version is not None and (not isinstance(version, str) or len(version) > 32):
        raise EvidenceError("collectorVersion must be a string of at most 32 characters.")
    elevated = document.get("elevated")
    if elevated is not None and not isinstance(elevated, bool):
        raise EvidenceError("elevated must be a boolean.")
    notes = document.get("notes")
    if notes is not None:
        if not isinstance(notes, list) or len(notes) > 20:
            raise EvidenceError("notes must be a list of at most 20 entries.")
        for note in notes:
            if not isinstance(note, str) or len(note) > MAX_NOTE_LENGTH:
                raise EvidenceError(f"Every note must be a string of at most {MAX_NOTE_LENGTH} characters.")

    observations = document.get("observations")
    if not isinstance(observations, list) or not observations:
        raise EvidenceError("observations must be a non-empty list.")
    if len(observations) > MAX_OBSERVATIONS:
        raise EvidenceError(f"observations exceeds {MAX_OBSERVATIONS} entries.")
    seen = set()
    for index, observation in enumerate(observations):
        if not isinstance(observation, dict):
            raise EvidenceError(f"Observation {index} must be an object.")
        for field in TEXT_FIELDS:
            limit = MAX_UNIT_LENGTH if field == "unit" else (MAX_ID_LENGTH if field == "id" else MAX_TEXT_LENGTH)
            _require_text(observation, field, index, limit)
        identity = observation["id"]
        if identity in seen:
            raise EvidenceError(f"Duplicate observation id {identity!r}.")
        seen.add(identity)
        availability = observation["availability"]
        if not isinstance(availability, str) or availability not in AVAILABILITY:
            raise EvidenceError(f"Observation {index} has unsupported availability {availability!r}.")
        note = observation.get("note")
        if note is not None and (not isinstance(note, str) or len(note) > MAX_NOTE_LENGTH):
            raise EvidenceError(f"Observation {index} note must be a string of at most {MAX_NOTE_LENGTH} characters.")
        value = observation.get("value")
        unit = UNIT_ALIASES.get(observation["unit"], observation["unit"])
        if availability == "observed":
            if value is None:
                raise EvidenceError(f"Observation {identity!r} is observed but carries no value.")
            if isinstance(value, bool):
                raise EvidenceError(f"Observation {identity!r} cannot carry a boolean value.")
            if isinstance(value, (int, float)):
                # Finiteness is a property of the number, not of its unit.
                if not math.isfinite(float(value)):
                    raise EvidenceError(f"Observation {identity!r} carries a non-finite value.")
            elif isinstance(value, str):
                if unit in NUMERIC_RANGES:
                    raise EvidenceError(f"Observation {identity!r} needs a numeric value for unit {unit!r}.")
            else:
                raise EvidenceError(f"Observation {identity!r} value must be text or a finite number.")
        elif value is not None:
            raise EvidenceError(
                f"Observation {identity!r} is {availability} but carries a value; "
                "availability and value disagree."
            )


def _clean_text(text: Any, limit: int = MAX_TEXT_LENGTH) -> str:
    """Strip control characters and bound untrusted text without changing its meaning."""
    cleaned = "".join(ch for ch in str(text) if ch >= " " or ch == "\t")
    cleaned = " ".join(cleaned.split())
    return cleaned[:limit]


def _escaped(text: Any, limit: int = MAX_TEXT_LENGTH) -> str:
    """Escape cleaned text exactly once so untrusted values stay inert in Markdown.

    Brackets and parentheses are escaped as well as the table and HTML characters:
    a device or sensor name must never become a link, an image or a heading.
    """
    cleaned = "".join(ch for ch in str(text) if ch >= " " or ch == "\t")
    for raw, replacement in MARKDOWN_ESCAPES:
        cleaned = cleaned.replace(raw, replacement)
    cleaned = " ".join(cleaned.split())
    return cleaned[:limit]


# ------------------------------------------------------------------ normalize


def normalize(document: Dict[str, Any]) -> Dict[str, Any]:
    validate(document)
    observations: List[Dict[str, Any]] = []
    counts = {state: 0 for state in AVAILABILITY}
    devices = sorted({raw["device"] for raw in document["observations"]})
    serial_aliases = {device: f"serial-{index}" for index, device in enumerate(devices, 1)}
    for raw in document["observations"]:
        unit = UNIT_ALIASES.get(raw["unit"], raw["unit"])
        availability = raw["availability"]
        value = raw.get("value")
        flags: List[str] = []
        if availability != "observed":
            value = None
        elif unit in NUMERIC_RANGES:
            numeric = float(value)
            low, high = NUMERIC_RANGES[unit]
            if not low <= numeric <= high:
                flags.append("out-of-range")
            value = numeric
        # A serial number stays in the collector output. The record keeps an alias
        # so a device can still be followed across rows without carrying identity.
        redacted = False
        if availability == "observed" and raw["sensor"] in SENSITIVE_SENSORS and value is not None:
            value = serial_aliases[raw["device"]]
            redacted = True
        counts[availability] += 1
        entry: Dict[str, Any] = {
            "id": _clean_text(raw["id"], MAX_ID_LENGTH),
            "device": _clean_text(raw["device"]),
            "sensor": _clean_text(raw["sensor"]),
            "kind": _clean_text(raw["kind"]),
            "unit": _clean_text(unit, MAX_UNIT_LENGTH),
            "value": value if value is None or isinstance(value, (int, float)) else _clean_text(value),
            "availability": availability,
            "source": _clean_text(raw["source"]),
        }
        note = raw.get("note")
        if note:
            entry["note"] = _clean_text(note, MAX_NOTE_LENGTH)
        if flags:
            entry["flags"] = flags
        if redacted:
            entry["redacted"] = "serial"
        observations.append(entry)
    observations.sort(key=lambda item: (item["device"], item["sensor"], item["id"]))
    origin = document.get("evidenceSource")
    status = document.get("status", "unavailable")
    notes = [_clean_text(note, MAX_NOTE_LENGTH) for note in (document.get("notes") or [])]
    notes = [note for note in notes if note]
    limitations = list(LIMITATIONS)
    if status in ("partial", "timeout"):
        limitations.append(
            f"The collector reported status '{status}': some readings were not collected."
        )
    return {
        "schemaVersion": SCHEMA_VERSION,
        "kind": EVIDENCE_KIND,
        "provenance": {
            "origin": origin or "unspecified",
            "synthetic": origin == "synthetic",
            "collected": origin == "collected",
        },
        "source": {
            "section": document["section"],
            "status": status,
            "capturedAtUtc": _clean_text(document.get("capturedAtUtc", ""), 64) or None,
            "windowsBuild": document.get("windowsBuild"),
            "collectorVersion": _clean_text(document.get("collectorVersion", ""), 32) or None,
            "elevated": document.get("elevated"),
        },
        "counts": counts,
        "observations": observations,
        "notes": notes,
        "derived": _derived_capacity(observations),
        "limitations": limitations,
    }


def _derived_capacity(observations: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Derive a figure per device. Never drop a device, never use an implausible value."""
    by_device: Dict[str, Dict[str, Dict[str, Any]]] = {}
    ambiguous: Dict[str, List[str]] = {}
    for observation in observations:
        sensor = observation["sensor"]
        if sensor not in CAPACITY_SENSORS:
            continue
        sensors = by_device.setdefault(observation["device"], {})
        if sensor in sensors:
            # Two readings for one device and one sensor cannot be reconciled, even
            # when their observation ids differ. Neither is used.
            ambiguous.setdefault(observation["device"], []).append(sensor)
        sensors[sensor] = observation
    if not by_device:
        return None
    batteries: List[Dict[str, Any]] = []
    incomplete: List[Dict[str, Any]] = []
    for device in sorted(by_device):
        values = by_device[device]
        if device in ambiguous:
            incomplete.append({
                "device": device,
                "reason": "duplicate-capacity",
                "sensors": sorted(set(ambiguous[device])),
            })
            continue
        missing = [sensor for sensor in CAPACITY_SENSORS if sensor not in values]
        if missing:
            incomplete.append({"device": device, "reason": "missing-capacity", "missing": missing})
            continue
        states: Dict[str, str] = {}
        usable = True
        for sensor in CAPACITY_SENSORS:
            entry = values[sensor]
            if entry["availability"] != "observed":
                usable = False
                states[sensor] = entry["availability"]
            elif entry.get("flags"):
                usable = False
                states[sensor] = "out-of-range"
            elif entry["unit"] != "mWh" or not isinstance(entry["value"], float):
                usable = False
                states[sensor] = "unusable-value"
        if not usable:
            incomplete.append({"device": device, "reason": "unusable-source", "availabilities": states})
            continue
        design_wh = round_half_away_from_zero(values["designCapacity"]["value"] / 1000, 3)
        full_wh = round_half_away_from_zero(values["fullChargeCapacity"]["value"] / 1000, 3)
        percent = retained_percent(design_wh, full_wh)
        if design_wh is None or full_wh is None or percent is None:
            incomplete.append({"device": device, "reason": "not-positive"})
            continue
        batteries.append({
            "device": device,
            "designCapacityWh": design_wh,
            "fullChargeCapacityWh": full_wh,
            "retainedCapacityPercent": percent,
            "capacityLostWh": capacity_lost_wh(design_wh, full_wh),
        })
    return {"batteries": batteries, "incomplete": incomplete}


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
    provenance = record["provenance"]
    lines = [f"# Hardware evidence: {_escaped(source['section'], 40)}", ""]
    lines.append(f"- Section status: {_escaped(source['status'], 40)}")
    lines.append(f"- Evidence origin: {_escaped(provenance['origin'], 40)}")
    if provenance["synthetic"]:
        lines.append("- This record was produced from a synthetic fixture, not from a machine.")
    if source.get("capturedAtUtc"):
        lines.append(f"- Captured (UTC): {_escaped(source['capturedAtUtc'], 64)}")
    version = _escaped(source.get("collectorVersion") or "unknown", 32)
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
        if observation.get("redacted"):
            value = f"{value} (alias; the raw value stays local)"
        if observation.get("flags"):
            value = f"{value} ({', '.join(observation['flags'])})"
        lines.append(
            "| {device} | {sensor} | {value} | {unit} | {availability} | {source} |".format(
                device=_escaped(observation["device"]), sensor=_escaped(observation["sensor"]),
                value=value, unit=_escaped(observation["unit"], MAX_UNIT_LENGTH),
                availability=observation["availability"], source=_escaped(observation["source"]),
            )
        )
    if record.get("notes"):
        lines.extend(["", "## Collector notes", ""])
        for note in record["notes"]:
            lines.append(f"- {_escaped(note, MAX_NOTE_LENGTH)}")
    derived = record.get("derived")
    if derived:
        lines.extend(["", "## Derived capacity", ""])
        if not derived["batteries"]:
            lines.append("No device reported both capacity figures, so no ratio was calculated.")
        for battery in derived["batteries"]:
            lines.append(f"### {_escaped(battery['device'], MAX_ID_LENGTH)}")
            lines.append("")
            lines.append(f"- Design capacity: {battery['designCapacityWh']} Wh")
            lines.append(f"- Reported full charge capacity: {battery['fullChargeCapacityWh']} Wh")
            lines.append(f"- Reported share of design: {battery['retainedCapacityPercent']}%")
            lines.append(f"- Reported difference from design: {battery['capacityLostWh']} Wh")
            lines.append("")
        if derived["incomplete"]:
            lines.append("Devices without a usable pair of capacity figures:")
            lines.append("")
            for item in derived["incomplete"]:
                missing = ", ".join(item.get("missing", []))
                if item.get("sensors"):
                    detail = "conflicting " + ", ".join(item["sensors"]) + " readings; none were used"
                elif missing:
                    detail = f"missing {missing}"
                elif item.get("availabilities"):
                    detail = ", ".join(
                        f"{sensor} {state}" for sensor, state in sorted(item["availabilities"].items())
                    )
                else:
                    detail = item["reason"]
                lines.append(f"- {_escaped(item['device'], MAX_ID_LENGTH)}: {detail}")
            lines.append("")
        lines.append(
            "The ratio describes reported energy only. It does not establish that a pack is safe, "
            "that it must be replaced, or how long a workload will run."
        )
    lines.extend(["", "## Limits", ""])
    for limitation in record["limitations"]:
        lines.append(f"- {limitation}")
    lines.extend([
        "",
        "Serial numbers appear as per-device aliases here; the raw values stay in the local",
        "collector output. Review model names before sharing. This report is written locally",
        "and is not a health score or a failure prediction.",
        "",
    ])
    return "\n".join(lines)


# ------------------------------------------------------------------------ CLI


def _capacity_report(design_wh: float, full_wh: float, earlier_design_wh: Optional[float],
                     earlier_full_wh: Optional[float], draw_w: Optional[float],
                     same_battery: bool = False) -> Dict[str, Any]:
    for name, value in (("design", design_wh), ("full", full_wh)):
        if not _positive(value):
            raise EvidenceError(f"--{name} must be a finite number greater than zero.")
    if draw_w is not None and not _positive(draw_w):
        raise EvidenceError("--draw must be a finite number greater than zero when supplied.")
    percent = retained_percent(design_wh, full_wh)
    if percent is None:
        raise EvidenceError("Both design and full charge capacity must be greater than zero.")
    report: Dict[str, Any] = {
        "designCapacityWh": design_wh,
        "fullChargeCapacityWh": full_wh,
        "retainedCapacityPercent": percent,
        "capacityLostWh": capacity_lost_wh(design_wh, full_wh),
        "limits": [
            "The ratio is arithmetic on two reported figures, not a safety check.",
            "No replacement threshold is applied. Use the maker's guidance for this model.",
        ],
    }
    if draw_w is not None:
        report["estimatedRuntimeMinutes"] = estimated_runtime_minutes(full_wh, draw_w)
    if earlier_full_wh is not None:
        if earlier_design_wh is None:
            raise EvidenceError(
                "--earlier-full needs --earlier-design: comparability is not established "
                "without the design figure the earlier report showed."
            )
        if not same_battery:
            raise EvidenceError(
                "--earlier-full needs --same-battery: a matching design figure does not "
                "establish that both readings came from one battery."
            )
        report["comparison"] = compare_readings(
            earlier_design_wh, earlier_full_wh, design_wh, full_wh, same_battery=True
        )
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
    capacity_parser.add_argument("--full", type=float, required=True, help="Reported full charge capacity in Wh.")
    capacity_parser.add_argument("--earlier-design", type=float, dest="earlier_design",
                                 help="Design capacity shown by the earlier report, in Wh.")
    capacity_parser.add_argument("--earlier-full", type=float, dest="earlier_full",
                                 help="Earlier reported full charge capacity in Wh.")
    capacity_parser.add_argument("--draw", type=float, help="Average system draw in W for a runtime estimate.")
    capacity_parser.add_argument("--same-battery", action="store_true", dest="same_battery",
                                 help="Confirm both readings came from one battery before comparing.")
    capacity_parser.add_argument("--format", choices=("text", "json"), default="text")

    arguments = parser.parse_args(argv)
    try:
        if arguments.command == "capacity":
            report = _capacity_report(arguments.design, arguments.full,
                                      arguments.earlier_design, arguments.earlier_full,
                                      arguments.draw, arguments.same_battery)
            if arguments.format == "json":
                print(json.dumps(report, indent=2, sort_keys=True))
            else:
                for key, value in report.items():
                    if isinstance(value, list):
                        for item in value:
                            print(f"{key}: {item}")
                    elif isinstance(value, dict):
                        for nested, nested_value in value.items():
                            print(f"{key}.{nested}: {nested_value}")
                    else:
                        print(f"{key}: {value}")
            return 0

        if arguments.input == "-":
            text = sys.stdin.read(MAX_INPUT_BYTES + 1)
        else:
            path = Path(arguments.input)
            if path.stat().st_size > MAX_INPUT_BYTES:
                raise EvidenceError(f"Input exceeds {MAX_INPUT_BYTES} bytes.")
            text = path.read_bytes().decode("utf-8")
        document = load_document(text)
        record = normalize(document)
        if arguments.format == "json":
            print(json.dumps(record, indent=2, sort_keys=True, allow_nan=False))
        else:
            print(render_markdown(record), end="")
        return 0
    except EvidenceError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"error: cannot read input ({error.strerror})", file=sys.stderr)
        return 2
    except UnicodeDecodeError:
        print("error: input is not valid UTF-8", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
