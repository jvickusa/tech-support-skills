"""Compare a matched-run manifest using matched-runs-v1.

Reads one local JSON file, checks that the runs are comparable, summarises each
state, and reports paired differences with a 95% interval and a decision. No
network access, no benchmark execution and no file writes.
"""
import argparse
import json
import math
import sys
from pathlib import Path

METHOD = "matched-runs-v1"
MAX_BYTES = 1024 * 1024
MAX_RUNS = 48
MAX_CONDITIONS = 40
MAX_TEXT = 200
EVIDENCE = {"planned", "synthetic", "observed"}
DECISIONS = {"improvement", "degradation", "equivalent", "inconclusive",
             "insufficient-evidence", "incomparable"}
PACKAGE_KEYS = {"hardware.cpu", "hardware.gpu", "hardware.memory", "hardware.motherboard",
                "hardware.storage", "hardware.power", "driver", "os.build", "display",
                "powerProfile"}
T_TABLE = [12.7062047, 4.3026527, 3.1824463, 2.7764451, 2.5705818, 2.4469119, 2.3646243,
           2.3060041, 2.2621572, 2.2281389, 2.2009852, 2.1788128, 2.1603687, 2.1447867,
           2.1314495, 2.1199053, 2.1098156, 2.1009220, 2.0930241, 2.0859634, 2.0796138,
           2.0738731, 2.0686576, 2.0638986, 2.0595386, 2.0555294, 2.0518305, 2.0484071,
           2.0452296, 2.0422725]


def ordinary_sum(values):
    """Left-to-right float addition, matching the website implementation."""
    total = 0.0
    for value in values:
        total += value
    return total


def t_quantile(degrees):
    return T_TABLE[degrees - 1] if 1 <= degrees <= 30 else 1.9599640


def mean(values):
    return ordinary_sum(values) / len(values)


def sample_sd(values):
    if len(values) < 2:
        return None
    average = mean(values)
    total = ordinary_sum((value - average) * (value - average) for value in values)
    return math.sqrt(total / (len(values) - 1))


def median(values):
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2


def condition_text(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field.")
        result[key] = value
    return result


def read_conditions(source, errors):
    conditions = {}
    if source is None:
        return conditions
    if not isinstance(source, dict):
        errors.append("conditions must be an object of named values.")
        return conditions
    if len(source) > MAX_CONDITIONS:
        errors.append(f"conditions may list at most {MAX_CONDITIONS} keys.")
    for key, value in source.items():
        if len(key) > 60:
            errors.append("A condition name is longer than 60 characters.")
            continue
        if value is not None and not isinstance(value, (str, int, float, bool)):
            errors.append(f"Condition {key} must be a string, number, boolean or null.")
            continue
        if isinstance(value, str) and len(value) > MAX_TEXT:
            errors.append(f"Condition {key} is longer than {MAX_TEXT} characters.")
            continue
        if isinstance(value, float) and not math.isfinite(value):
            errors.append(f"Condition {key} must be a finite number.")
            continue
        conditions[key] = value
    return conditions


def compare_runs(source):
    errors = []
    warnings = []
    empty = {
        "ok": False, "errors": errors, "warnings": warnings, "evidence": "planned",
        "metric": None, "comparability": {"comparable": False, "differing": [], "declared": []},
        "states": {"a": None, "b": None}, "pairs": [], "excluded": [], "delta": None,
        "interval": None, "decision": "incomparable", "decisionReason": "invalid-input",
    }
    if not isinstance(source, dict):
        errors.append("The comparison must be a JSON object.")
        return empty
    if source.get("schemaVersion") != 1:
        errors.append("schemaVersion must be 1.")
    if source.get("kind") != "matched-run-manifest":
        errors.append('kind must be "matched-run-manifest".')
    evidence = source.get("evidence", "planned")
    if evidence not in EVIDENCE:
        errors.append('evidence must be "planned", "synthetic" or "observed".')
        evidence = "planned"
    if evidence == "synthetic":
        warnings.append("Practice data: synthetic values show the arithmetic, not a machine result.")
    if evidence == "planned":
        warnings.append("These runs are still planned: enter one summary per run before comparing.")

    metric_source = source.get("primaryMetric") if isinstance(source.get("primaryMetric"), dict) else {}
    metric_id = metric_source.get("id") if isinstance(metric_source.get("id"), str) else ""
    metric_unit = metric_source.get("unit") if isinstance(metric_source.get("unit"), str) else ""
    direction = metric_source.get("direction")
    if not metric_id.strip():
        errors.append("primaryMetric.id is required.")
    if not metric_unit.strip():
        errors.append("primaryMetric.unit is required.")
    if direction not in ("higher", "lower"):
        errors.append('primaryMetric.direction must be "higher" or "lower".')
        direction = None
    margin = metric_source.get("minimumWorthwhile")
    if margin is not None:
        if isinstance(margin, bool) or not isinstance(margin, (int, float)) \
                or not math.isfinite(margin) or margin <= 0:
            errors.append("primaryMetric.minimumWorthwhile must be a positive number, or null.")
            margin = float("nan")

    document_conditions = read_conditions(source.get("conditions"), errors)
    scope = "package" if source.get("comparisonScope") == "package" else "single-change"
    declared = [key for key in source.get("declaredChanges", []) if isinstance(key, str)] \
        if isinstance(source.get("declaredChanges", []), list) else []
    if declared and scope != "package":
        errors.append('Declared differences require comparisonScope "package".')
    for key in declared:
        if key not in PACKAGE_KEYS:
            errors.append(f"Declared difference {key} is not an allowed package change.")

    raw_runs = source.get("runs")
    if not isinstance(raw_runs, list):
        errors.append("runs must be a list.")
        return empty
    if len(raw_runs) > MAX_RUNS:
        errors.append(f"runs may contain at most {MAX_RUNS} entries.")

    runs = []
    for index, item in enumerate(raw_runs[:MAX_RUNS]):
        run = item if isinstance(item, dict) else {}
        run_id = run.get("id").strip() if isinstance(run.get("id"), str) else ""
        pair_id = run.get("pairId").strip() if isinstance(run.get("pairId"), str) else ""
        state = run.get("state") if run.get("state") in ("A", "B") else None
        if not run_id:
            errors.append(f"Run {index + 1} needs an id.")
        if not pair_id:
            errors.append(f"Run {run_id or index + 1} needs a pairId.")
        if state is None:
            errors.append(f'Run {run_id or index + 1} must set state to "A" or "B".')
        status = run.get("status", "missing")
        if not isinstance(status, str):
            status = "missing"
        if status not in ("planned", "ok", "excluded", "missing"):
            errors.append(f"Run {run_id or index + 1} has an unsupported status.")
        metrics = run.get("metrics") if isinstance(run.get("metrics"), dict) else {}
        raw = metrics.get(metric_id) if metric_id else None
        value = None
        if isinstance(raw, bool):
            errors.append(f"Run {run_id or index + 1} has a non-numeric {metric_id or 'metric'} value.")
        elif isinstance(raw, (int, float)):
            if math.isfinite(raw):
                value = float(raw)
            else:
                errors.append(f"Run {run_id or index + 1} has a non-finite {metric_id or 'metric'} value.")
        elif raw is not None:
            errors.append(f"Run {run_id or index + 1} has a non-numeric {metric_id or 'metric'} value.")
        conditions = dict(document_conditions)
        conditions.update(read_conditions(run.get("conditions"), errors))
        runs.append({
            "id": run_id, "pairId": pair_id, "state": state or "A", "status": status,
            "conditions": conditions, "value": value,
        })

    identifiers = [run["id"] for run in runs if run["id"]]
    duplicates = sorted({value for value in identifiers if identifiers.count(value) > 1})
    if duplicates:
        errors.append("Run ids must be unique: " + ", ".join(duplicates) + ".")
    if errors:
        return empty

    def usable(run):
        return run["value"] is not None and run["status"] not in ("excluded", "missing")

    analyzed = [run for run in runs if usable(run)]
    excluded = [{"id": run["id"],
                 "reason": f"status {run['status']}" if run["status"] in ("excluded", "missing")
                 else f"no {metric_id} value"} for run in runs if not usable(run)]
    if any(run["status"] == "planned" for run in analyzed):
        warnings.append("Some recorded runs are still marked planned; confirm each value against its capture.")

    keys = sorted({key for run in analyzed for key in run["conditions"]})
    differing = []
    for key in keys:
        values = sorted({condition_text(run["conditions"].get(key)) for run in analyzed})
        if len(values) > 1:
            differing.append({"key": key, "values": values})
    undeclared = [item for item in differing if item["key"] not in declared]
    comparable = not undeclared
    if undeclared:
        warnings.append("Runs differ on " + ", ".join(item["key"] for item in undeclared)
                        + "; the comparison is unavailable until those conditions match or are declared.")

    states = {"a": None, "b": None}
    for label, state in (("a", "A"), ("b", "B")):
        values = [run["value"] for run in analyzed if run["state"] == state]
        if not values:
            continue
        average = mean(values)
        sd = sample_sd(values)
        states[label] = {
            "state": state, "runs": len(values), "mean": average, "sd": sd,
            "cv": None if sd is None or average <= 0 else sd / average,
            "min": min(values), "max": max(values),
        }

    pairs = []
    for pair_id in dict.fromkeys(run["pairId"] for run in analyzed):
        first = next((run for run in analyzed if run["pairId"] == pair_id and run["state"] == "A"), None)
        second = next((run for run in analyzed if run["pairId"] == pair_id and run["state"] == "B"), None)
        if first is None or second is None:
            excluded.append({"id": pair_id,
                             "reason": "no usable A run" if first is None else "no usable B run"})
            continue
        delta = second["value"] - first["value"]
        pairs.append({"pairId": pair_id, "a": first["value"], "b": second["value"],
                      "delta": delta, "effect": delta if direction == "higher" else -delta})

    effects = [pair["effect"] for pair in pairs]
    delta = None
    if effects:
        delta = {
            "n": len(effects), "mean": mean(effects), "median": median(effects),
            "sd": sample_sd(effects), "min": min(effects), "max": max(effects),
            "relative": mean(effects) / abs(states["a"]["mean"])
            if states["a"] and states["a"]["mean"] != 0 else None,
        }
    interval = None
    if delta and delta["n"] >= 2 and delta["sd"] is not None:
        t = t_quantile(delta["n"] - 1)
        margin_of_error = t * delta["sd"] / math.sqrt(delta["n"])
        interval = {"lower": delta["mean"] - margin_of_error,
                    "upper": delta["mean"] + margin_of_error,
                    "t": t, "margin": margin_of_error}

    guardrails = source.get("guardrails") if isinstance(source.get("guardrails"), list) else []
    guardrail_failed = any(isinstance(item, dict) and item.get("met") is False for item in guardrails)
    guardrail_unknown = any(isinstance(item, dict) and item.get("met") not in (True, False)
                            for item in guardrails)
    if guardrail_unknown:
        warnings.append("At least one guardrail is unrecorded; record it before keeping a change.")

    decision = "inconclusive"
    reason = "interval-spans-margin"
    numeric_margin = isinstance(margin, (int, float)) and not isinstance(margin, bool) \
        and math.isfinite(margin)
    if not analyzed:
        decision, reason = "insufficient-evidence", "no-usable-runs"
    elif states["a"] is None or states["b"] is None:
        decision, reason = "insufficient-evidence", "one-state-missing"
    elif not comparable:
        decision, reason = "incomparable", "condition-difference"
    elif not numeric_margin:
        decision, reason = "insufficient-evidence", "no-margin"
    elif guardrail_failed:
        decision, reason = "degradation", "guardrail-failed"
    elif interval is None:
        decision, reason = "insufficient-evidence", "fewer-than-two-pairs"
    elif interval["lower"] > margin:
        decision, reason = "improvement", "interval-above-margin"
    elif interval["upper"] < -margin:
        decision, reason = "degradation", "interval-below-margin"
    elif interval["lower"] >= -margin and interval["upper"] <= margin:
        decision, reason = "equivalent", "interval-inside-margin"

    assert decision in DECISIONS
    return {
        "ok": True, "errors": errors, "warnings": warnings, "evidence": evidence,
        "metric": {"id": metric_id, "unit": metric_unit, "direction": direction,
                   "minimumWorthwhile": None if not numeric_margin else margin},
        "comparability": {"comparable": comparable, "differing": differing, "declared": declared},
        "states": states, "pairs": pairs, "excluded": excluded, "delta": delta,
        "interval": interval, "decision": decision, "decisionReason": reason,
    }


def format_number(value, unit):
    if value is None or not math.isfinite(value):
        return "Unavailable"
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return f"{text} {unit}".strip()


def render(result):
    if not result["ok"]:
        return "The manifest cannot be compared yet:\n" + "\n".join(f"- {error}" for error in result["errors"])
    unit = result["metric"]["unit"]
    lines = [
        f"Matched-run comparison ({result['evidence']})",
        f"Decision: {result['decision']} ({result['decisionReason']})",
        f"Metric: {result['metric']['id']} ({unit}), {result['metric']['direction']} is better",
        "",
        "Repeated-run summary:",
    ]
    for label, state in (("A", result["states"]["a"]), ("B", result["states"]["b"])):
        if state is None:
            lines.append(f"  {label}: unavailable")
            continue
        lines.append(
            f"  {label}: {state['runs']} runs, mean {format_number(state['mean'], unit)}, "
            f"sample SD {format_number(state['sd'], unit)}, "
            f"CV {format_number(state['cv'], '')}, range {format_number(state['min'], unit)} "
            f"to {format_number(state['max'], unit)}")
    lines.extend(["", "Matched pairs:"])
    for pair in result["pairs"]:
        lines.append(f"  {pair['pairId']}: A {format_number(pair['a'], unit)}, "
                     f"B {format_number(pair['b'], unit)}, difference {format_number(pair['delta'], unit)}")
    if result["delta"]:
        lines.extend(["", f"Usable pairs: {result['delta']['n']}",
                      f"Mean difference toward better: {format_number(result['delta']['mean'], unit)}",
                      f"Pair-to-pair SD: {format_number(result['delta']['sd'], unit)}"])
    if result["interval"]:
        lines.append(f"95% interval: {format_number(result['interval']['lower'], unit)} to "
                     f"{format_number(result['interval']['upper'], unit)}")
    else:
        lines.append("95% interval: unavailable (fewer than two usable pairs or no spread)")
    lines.append(f"Chosen margin: {format_number(result['metric']['minimumWorthwhile'], unit)}")
    if result["excluded"]:
        lines.append("Left out: " + "; ".join(f"{item['id']} ({item['reason']})"
                                              for item in result["excluded"]))
    if result["warnings"]:
        lines.extend(["", "Before using this comparison:"] + [f"- {item}" for item in result["warnings"]])
    lines.extend([
        "",
        "A wide interval is inconclusive, not proof of no effect. One scene and one machine",
        "are not a universal result. Report the pair values and the decision, not only a percentage.",
    ])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Compare one local matched-run manifest.")
    parser.add_argument("manifest")
    parser.add_argument("--json", action="store_true", help="Print the comparison as JSON.")
    args = parser.parse_args(argv)

    path = Path(args.manifest)
    try:
        if not path.is_file():
            raise ValueError("Choose a readable manifest file.")
        if path.stat().st_size > MAX_BYTES:
            raise ValueError("Choose a manifest of 1 MiB or less.")
        source = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_fields)
    except (OSError, ValueError, UnicodeDecodeError) as error:
        print(str(error) or "The manifest could not be read.", file=sys.stderr)
        return 2

    result = compare_runs(source)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(render(result))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
