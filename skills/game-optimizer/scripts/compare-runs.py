"""Compare a matched-run manifest using matched-runs-v1.

Reads one local JSON file, checks that the evidence, the conditions, the pair set
and the guardrails support a comparison, then reports descriptive and paired
statistics with the decision it can actually justify. No network access, no
benchmark execution and no file writes.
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
MAX_CONDITION_TEXT = 200
MAX_CONDITION_KEY = 60
MAX_MAGNITUDE = 1e12
EVIDENCE = {"planned", "synthetic", "observed"}
STATUSES = {"planned", "ok", "missing", "excluded", "failed", "abandoned"}
DESIGNS = {"counterbalanced-pairs", "sequential-before-after"}
REQUIRED_CONDITIONS = ("game", "build", "scene", "capture.method", "capture.version",
                       "metric.definition", "frameStream", "workload")
PACKAGE_KEYS = {"hardware.cpu", "hardware.gpu", "hardware.memory", "hardware.motherboard",
                "hardware.storage", "hardware.power", "driver", "os.build", "display",
                "powerProfile"}
T_TABLE = [12.7062047, 4.3026527, 3.1824463, 2.7764451, 2.5705818, 2.4469119, 2.3646243,
           2.3060041, 2.2621572, 2.2281389, 2.2009852, 2.1788128, 2.1603687, 2.1447867,
           2.1314495, 2.1199053, 2.1098156, 2.1009220, 2.0930241, 2.0859634, 2.0796138,
           2.0738731, 2.0686576, 2.0638986, 2.0595386, 2.0555294, 2.0518305, 2.0484071,
           2.0452296, 2.0422725]


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def number_identity(value):
    """Match JavaScript String(number) closely enough for condition identity."""
    if isinstance(value, int):
        return str(value)
    if value.is_integer():
        return str(int(value))
    return repr(value)


def canonical(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean:" + ("true" if value else "false")
    if is_number(value):
        return "number:" + number_identity(value)
    return "string:" + str(value)


def condition_type(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if is_number(value):
        return "number"
    return "string"


def display_condition(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if is_number(value):
        return number_identity(value)
    return str(value)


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
    variance = total / (len(values) - 1)
    return math.sqrt(variance) if math.isfinite(variance) else None


def median(values):
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2


def decimals_of(values):
    decimals = 0
    for value in values:
        text = number_identity(value)
        if "." in text:
            decimals = max(decimals, len(text.split(".")[1]))
        if decimals >= 6:
            break
    return min(decimals, 3)


def observed_step(values):
    ordered = sorted(set(values))
    smallest = None
    for index in range(1, len(ordered)):
        step = ordered[index] - ordered[index - 1]
        if step > 0 and (smallest is None or step < smallest):
            smallest = step
    return smallest


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field: " + key)
        result[key] = value
    return result


def read_conditions(source, errors, label):
    conditions = {}
    if source is None:
        return conditions
    if not isinstance(source, dict):
        errors.append(f"{label} must be an object of named values.")
        return conditions
    if len(source) > MAX_CONDITIONS:
        errors.append(f"{label} may list at most {MAX_CONDITIONS} keys.")
    for key, value in source.items():
        if not key.strip() or len(key) > MAX_CONDITION_KEY:
            errors.append(f"A condition name in {label} must be 1 to {MAX_CONDITION_KEY} characters.")
            continue
        if value is not None and not isinstance(value, (str, int, float, bool)):
            errors.append(f"Condition {key} in {label} must be a string, number, boolean or null.")
            continue
        if isinstance(value, str) and len(value) > MAX_CONDITION_TEXT:
            errors.append(f"Condition {key} in {label} is longer than {MAX_CONDITION_TEXT} characters.")
            continue
        if is_number(value) and (not math.isfinite(value) or abs(value) > MAX_MAGNITUDE):
            errors.append(f"Condition {key} in {label} must be a finite number within {MAX_MAGNITUDE}.")
            continue
        conditions[key] = value
    return conditions


def read_metric_value(metrics, metric_id, run_id, errors):
    if metrics is None:
        return None
    if not isinstance(metrics, dict):
        errors.append(f"Run {run_id} must list metrics as an object.")
        return None
    if metric_id not in metrics:
        return None
    raw = metrics[metric_id]
    if raw is None:
        return None
    if isinstance(raw, bool) or not is_number(raw):
        errors.append(f"Run {run_id} has a non-numeric {metric_id} value.")
        return None
    if not math.isfinite(raw) or abs(raw) > MAX_MAGNITUDE:
        errors.append(f"Run {run_id} has a non-finite or out-of-range {metric_id} value.")
        return None
    return float(raw)


def state_condition(runs, key):
    present = [run for run in runs if key in run["conditions"]]
    if not runs or not present:
        return {"kind": "absent", "values": []}
    identities = sorted({canonical(run["conditions"][key]) for run in present})
    if len(present) != len(runs) or len(identities) > 1:
        return {"kind": "mixed", "values": [item.split(":", 1)[1] for item in identities]}
    return {"kind": "single", "value": present[0]["conditions"][key], "values": identities}


def empty_result(errors, warnings):
    return {
        "ok": False, "errors": errors, "warnings": warnings, "evidence": "planned",
        "design": None, "experimentId": "", "objective": "", "factor": None, "metric": None,
        "comparability": {"comparable": False, "reason": "condition-unestablished",
                          "matching": [], "differing": [], "unestablished": [],
                          "missingRequired": [], "unstable": [], "declared": []},
        "states": {"a": None, "b": None}, "pairs": [], "blocks": [], "excluded": [],
        "delta": None, "interval": None, "resolution": {"decimals": 0, "observedStep": None},
        "guardrails": {"entries": [], "failed": [], "unknown": []},
        "independence": {"unit": "none", "sessions": 0, "inference": "withheld",
                         "note": "The manifest is invalid."},
        "counts": {"recorded": 0, "usable": 0, "planned": 0},
        "decision": "incomparable", "decisionReason": "invalid-input",
        "decisionBasis": "evidence",
    }


def compare_runs(source):
    errors = []
    warnings = []
    if not isinstance(source, dict):
        errors.append("The comparison must be a JSON object.")
        return empty_result(errors, warnings)

    if source.get("schemaVersion") != 1 or isinstance(source.get("schemaVersion"), bool):
        errors.append("schemaVersion must be 1.")
    if source.get("kind") != "matched-run-manifest":
        errors.append('kind must be "matched-run-manifest".')
    if source.get("method") != METHOD:
        errors.append(f'method must be "{METHOD}".')

    evidence = source.get("evidence")
    if evidence not in EVIDENCE:
        errors.append('evidence must be "planned", "synthetic" or "observed".')
    evidence_label = evidence if evidence in ("synthetic", "observed") else "planned"

    design = source.get("design") if source.get("design") in DESIGNS else None
    if design is None:
        errors.append('design must be "counterbalanced-pairs" or "sequential-before-after".')

    experiment_id = source.get("experimentId")
    experiment_id = experiment_id.strip() if isinstance(experiment_id, str) else ""
    if not (len(experiment_id) == 8 and all(character in "0123456789abcdef" for character in experiment_id)):
        errors.append("experimentId must be eight lowercase hex characters.")
    objective = source.get("objective")
    objective = objective.strip() if isinstance(objective, str) else ""
    if not objective:
        errors.append("objective is required.")
    elif len(objective) > 200:
        errors.append("objective must be 200 characters or fewer.")

    factor = None
    raw_factor = source.get("factor")
    if not isinstance(raw_factor, dict):
        errors.append("factor is required.")
    else:
        name = raw_factor.get("name").strip() if isinstance(raw_factor.get("name"), str) else ""
        state_a_label = raw_factor.get("a").strip() if isinstance(raw_factor.get("a"), str) else ""
        state_b_label = raw_factor.get("b").strip() if isinstance(raw_factor.get("b"), str) else ""
        if not name:
            errors.append("factor.name is required.")
        if not state_a_label or not state_b_label:
            errors.append("factor.a and factor.b are required.")
        if state_a_label and state_b_label and state_a_label.lower() == state_b_label.lower():
            errors.append("factor.a and factor.b must differ.")
        if len(name) > 60 or len(state_a_label) > 40 or len(state_b_label) > 40:
            errors.append("factor fields are too long.")
        factor = {"name": name, "a": state_a_label, "b": state_b_label}

    metric_source = source.get("primaryMetric") if isinstance(source.get("primaryMetric"), dict) else {}
    metric_id = metric_source.get("id")
    metric_id = metric_id.strip() if isinstance(metric_id, str) else ""
    metric_unit = metric_source.get("unit")
    metric_unit = metric_unit.strip() if isinstance(metric_unit, str) else ""
    direction = metric_source.get("direction") if metric_source.get("direction") in ("higher", "lower") else None
    if not metric_id:
        errors.append("primaryMetric.id is required.")
    elif len(metric_id) > 40:
        errors.append("primaryMetric.id must be 40 characters or fewer.")
    if not metric_unit:
        errors.append("primaryMetric.unit is required.")
    elif len(metric_unit) > 20:
        errors.append("primaryMetric.unit must be 20 characters or fewer.")
    if direction is None:
        errors.append('primaryMetric.direction must be "higher" or "lower".')
    margin = None
    raw_margin = metric_source.get("minimumWorthwhile")
    if raw_margin is not None:
        if not is_number(raw_margin) or not math.isfinite(raw_margin) \
                or raw_margin <= 0 or raw_margin > MAX_MAGNITUDE:
            errors.append("primaryMetric.minimumWorthwhile must be a positive number, or null.")
        else:
            margin = float(raw_margin)

    document_conditions = read_conditions(source.get("conditions"), errors, "conditions")

    scope = source.get("comparisonScope")
    if scope not in ("single-change", "package"):
        errors.append('comparisonScope must be "single-change" or "package".')
    raw_declared = source.get("declaredChanges", [])
    if raw_declared is not None and not isinstance(raw_declared, list):
        errors.append("declaredChanges must be a list.")
        raw_declared = []
    declared = []
    for key in raw_declared or []:
        if not isinstance(key, str) or not key.strip():
            errors.append("Each declared change must be a non-empty key.")
            continue
        if key in declared:
            errors.append(f"Declared change {key} is listed twice.")
        if key not in PACKAGE_KEYS:
            errors.append(f"Declared difference {key} is not an allowed package change.")
        declared.append(key)
    if declared and scope != "package":
        errors.append('Declared differences require comparisonScope "package".')
    if scope == "package" and not declared:
        errors.append('comparisonScope "package" requires at least one declared change.')

    order_seed = source.get("orderSeed")
    order_seed = order_seed.strip() if isinstance(order_seed, str) else ""
    if not order_seed:
        errors.append("orderSeed is required.")
    elif len(order_seed) > 80:
        errors.append("orderSeed must be 80 characters or fewer.")

    raw_runs = source.get("runs")
    if not isinstance(raw_runs, list):
        errors.append("runs must be a list.")
        return empty_result(errors, warnings)
    if not raw_runs:
        errors.append("runs must contain at least one entry.")
    if len(raw_runs) > MAX_RUNS:
        errors.append(f"runs may contain at most {MAX_RUNS} entries.")

    blocks = source.get("blocks")
    if isinstance(blocks, bool) or not isinstance(blocks, int) or not 1 <= blocks <= 12:
        errors.append("blocks must be a whole number from 1 to 12.")
        block_count = 1
    else:
        block_count = blocks

    runs = []
    for index, item in enumerate(raw_runs[:MAX_RUNS]):
        if not isinstance(item, dict):
            errors.append(f"Run {index + 1} must be an object.")
            continue
        run_id = item.get("id").strip() if isinstance(item.get("id"), str) else ""
        if not run_id:
            errors.append(f"Run {index + 1} needs an id.")
        elif len(run_id) > 40:
            errors.append(f"Run {run_id} has an id longer than 40 characters.")

        pair_id = item.get("pairId")
        if pair_id is None or pair_id == "":
            pair_id = None
        elif isinstance(pair_id, str) and pair_id.strip():
            pair_id = pair_id.strip()
        else:
            errors.append(f"Run {run_id or index + 1} has an unusable pairId.")
            pair_id = None
        if design == "counterbalanced-pairs" and pair_id is None:
            errors.append(f"Run {run_id or index + 1} needs a pairId for a counterbalanced comparison.")
        if design == "sequential-before-after" and pair_id is not None:
            errors.append(f"Run {run_id or index + 1} must not set pairId in a sequential comparison.")

        state = item.get("state") if item.get("state") in ("A", "B") else None
        if state is None:
            errors.append(f'Run {run_id or index + 1} must set state to "A" or "B".')

        status = item.get("status") if item.get("status") in STATUSES else None
        if status is None:
            errors.append(f"Run {run_id or index + 1} has an unsupported status.")

        block_id = item.get("blockId")
        if isinstance(block_id, bool) or not isinstance(block_id, int) \
                or not 1 <= block_id <= block_count:
            errors.append(f"Run {run_id or index + 1} needs a blockId from 1 to {block_count}.")
            block_id = 1
        sequence = item.get("sequence")
        if isinstance(sequence, bool) or not isinstance(sequence, int) or not 1 <= sequence <= 2:
            errors.append(f"Run {run_id or index + 1} needs a sequence of 1 or 2.")
            sequence = 1

        value = read_metric_value(item.get("metrics"), metric_id, run_id or str(index + 1), errors) \
            if metric_id else None
        if status == "planned" and value is not None:
            errors.append(f"Run {run_id or index + 1} is still planned and must not carry a {metric_id} value.")
        if status == "ok" and value is None:
            warnings.append(f"Run {run_id or index + 1} is marked ok but has no {metric_id} value, so it is left out.")

        conditions = dict(document_conditions)
        conditions.update(read_conditions(item.get("conditions"), errors,
                                          f"run {run_id or index + 1} conditions"))
        runs.append({
            "id": run_id, "pairId": pair_id, "blockId": block_id, "sequence": sequence,
            "state": state or "A", "status": status or "missing",
            "conditions": conditions, "value": value,
        })

    identifiers = [run["id"] for run in runs if run["id"]]
    duplicates = sorted({value for value in identifiers if identifiers.count(value) > 1})
    if duplicates:
        errors.append("Run ids must be unique: " + ", ".join(duplicates) + ".")

    if design == "counterbalanced-pairs":
        pair_runs = {}
        for run in runs:
            if run["pairId"]:
                pair_runs.setdefault(run["pairId"], []).append(run)
        for pair_id, group in pair_runs.items():
            for state in ("A", "B"):
                matching = [run for run in group if run["state"] == state]
                if len(matching) > 1:
                    errors.append(f"Pair {pair_id} declares {len(matching)} {state} runs; each pair takes exactly one.")
            block_ids = sorted({run["blockId"] for run in group})
            if len(block_ids) > 1:
                errors.append(f"Pair {pair_id} spans blocks "
                              f"{' and '.join(str(item) for item in block_ids)}; a pair belongs to one session.")
            if len(group) == 2 and len({run["sequence"] for run in group}) == 1:
                errors.append(f"Pair {pair_id} records the same sequence for both runs.")
        pairs_declared = source.get("pairs")
        if isinstance(pairs_declared, bool) or not isinstance(pairs_declared, int) \
                or not 1 <= pairs_declared <= 24:
            errors.append("pairs must be a whole number from 1 to 24.")
        elif pairs_declared != len(pair_runs):
            errors.append(f"pairs says {pairs_declared} but the runs declare {len(pair_runs)} pair ids.")
    elif design == "sequential-before-after":
        if source.get("pairs") not in (0, None):
            errors.append("pairs must be 0 for a sequential comparison.")

    guardrail_entries = []
    raw_guardrails = source.get("guardrails")
    if raw_guardrails is not None and not isinstance(raw_guardrails, list):
        errors.append("guardrails must be a list.")
        raw_guardrails = []
    raw_guardrails = raw_guardrails or []
    if len(raw_guardrails) > 10:
        errors.append("guardrails may contain at most 10 entries.")
    seen_guardrails = set()
    for index, item in enumerate(raw_guardrails[:10]):
        if not isinstance(item, dict):
            errors.append(f"Guardrail {index + 1} must be an object.")
            continue
        guardrail_id = item.get("id").strip() if isinstance(item.get("id"), str) else ""
        label = item.get("label").strip() if isinstance(item.get("label"), str) else ""
        if not guardrail_id:
            errors.append(f"Guardrail {index + 1} needs an id.")
        elif guardrail_id in seen_guardrails:
            errors.append(f"Guardrail id {guardrail_id} is listed twice.")
        else:
            seen_guardrails.add(guardrail_id)
        if not label:
            errors.append(f"Guardrail {guardrail_id or index + 1} needs a label.")
        elif len(label) > 80:
            errors.append(f"Guardrail {guardrail_id or index + 1} has a label longer than 80 characters.")
        met = item.get("met")
        if met is not None and not isinstance(met, bool):
            errors.append(f"Guardrail {guardrail_id or index + 1} must set met to true, false or null.")
            continue
        guardrail_entries.append({"id": guardrail_id or f"g{index + 1}", "label": label, "met": met})

    if errors:
        return empty_result(errors, warnings)

    def usable(run):
        return run["status"] == "ok" and run["value"] is not None

    usable_runs = [run for run in runs if usable(run)]
    planned_runs = [run for run in runs if run["status"] == "planned"]
    excluded = [{"id": run["id"],
                 "reason": f"no {metric_id} value" if run["status"] == "ok"
                 else f"status {run['status']}"} for run in runs if not usable(run)]

    state_a_runs = [run for run in usable_runs if run["state"] == "A"]
    state_b_runs = [run for run in usable_runs if run["state"] == "B"]

    states = {"a": None, "b": None}
    for label, group in (("a", state_a_runs), ("b", state_b_runs)):
        values = [run["value"] for run in group]
        if not values:
            continue
        average = mean(values)
        sd = sample_sd(values)
        states[label] = {
            "state": "A" if label == "a" else "B", "runs": len(values), "mean": average,
            "sd": sd, "cv": None if sd is None or average <= 0 else sd / average,
            "min": min(values), "max": max(values),
        }

    pairs = []
    block_summaries = []
    if design == "counterbalanced-pairs":
        for pair_id in dict.fromkeys(run["pairId"] for run in usable_runs):
            first = next((run for run in state_a_runs if run["pairId"] == pair_id), None)
            second = next((run for run in state_b_runs if run["pairId"] == pair_id), None)
            if first is None or second is None:
                excluded.append({"id": pair_id,
                                 "reason": "no usable A run" if first is None else "no usable B run"})
                continue
            difference = second["value"] - first["value"]
            pairs.append({"pairId": pair_id, "blockId": first["blockId"],
                          "a": first["value"], "b": second["value"], "delta": difference,
                          "effect": difference if direction == "higher" else -difference})
        for block_id in range(1, block_count + 1):
            in_block = [pair for pair in pairs if pair["blockId"] == block_id]
            if not in_block:
                continue
            effects = [pair["effect"] for pair in in_block]
            block_summaries.append({
                "blockId": block_id, "pairs": len(in_block),
                "aMean": mean([pair["a"] for pair in in_block]),
                "bMean": mean([pair["b"] for pair in in_block]),
                "meanEffect": mean(effects), "sd": sample_sd(effects),
            })

    all_keys = sorted(set(REQUIRED_CONDITIONS)
                      | {key for run in usable_runs for key in run["conditions"]})
    matching = []
    differing = []
    unestablished = []
    unstable = []
    for key in all_keys:
        first = state_condition(state_a_runs, key)
        second = state_condition(state_b_runs, key)
        if first["kind"] == "mixed" or second["kind"] == "mixed":
            unstable.append({"key": key, "values": sorted(set(first["values"]) | set(second["values"]))})
            continue
        if first["kind"] == "absent" or second["kind"] == "absent":
            unestablished.append(key)
            continue
        if canonical(first["value"]) == canonical(second["value"]):
            matching.append(key)
            continue
        differing.append({
            "key": key,
            "a": display_condition(first["value"]), "aType": condition_type(first["value"]),
            "b": display_condition(second["value"]), "bType": condition_type(second["value"]),
            "declared": key in declared,
        })
    missing_required = [key for key in REQUIRED_CONDITIONS if key in unestablished]
    undeclared = [item for item in differing if not item["declared"]]
    if unstable:
        reason = "condition-unstable"
    elif undeclared:
        reason = "condition-differs"
    elif missing_required:
        reason = "condition-unestablished"
    else:
        reason = "established"
    comparable = reason == "established"

    for key in declared:
        if key not in {item["key"] for item in differing}:
            warnings.append(f"Declared change {key} was not observed between the two states.")
    if undeclared:
        warnings.append("Runs differ on " + ", ".join(item["key"] for item in undeclared)
                        + "; those differences are not declared, so the comparison is not usable.")
    if missing_required:
        warnings.append("Required conditions are not established in one or both states: "
                        + ", ".join(missing_required)
                        + ". An absent value on both sides is not agreement.")
    if unstable:
        warnings.append("A condition changed inside one state: "
                        + ", ".join(item["key"] for item in unstable)
                        + ". Those runs are not one configuration.")
    if any(item["aType"] != item["bType"] for item in differing):
        warnings.append("A condition changed type between states, for example a number and a string. "
                        "The values are not interchangeable.")

    effects = [pair["effect"] for pair in pairs]
    baseline = mean([pair["a"] for pair in pairs]) if pairs else 0.0
    delta = None
    if effects:
        average = mean(effects)
        delta = {
            "n": len(effects), "mean": average, "median": median(effects),
            "sd": sample_sd(effects), "min": min(effects), "max": max(effects),
            "baseline": baseline,
            "relative": average / abs(baseline) if baseline != 0 else None,
        }

    usable_values = [run["value"] for run in usable_runs]
    step = observed_step(usable_values)
    interval = None
    if delta and delta["n"] >= 2 and delta["sd"] is not None \
            and math.isfinite(delta["mean"]) and math.isfinite(delta["sd"]):
        degrees = delta["n"] - 1
        t = t_quantile(degrees)
        error = t * delta["sd"] / math.sqrt(delta["n"])
        if math.isfinite(error):
            lower = delta["mean"] - error
            upper = delta["mean"] + error
            if math.isfinite(lower) and math.isfinite(upper):
                interval = {
                    "lower": lower, "upper": upper, "t": t, "margin": error, "df": degrees,
                    "zeroSpread": delta["sd"] == 0, "observedStep": step,
                    "narrowerThanStep": step is not None and (upper - lower) < step,
                }

    failed = [entry["id"] for entry in guardrail_entries if entry["met"] is False]
    unknown = [entry["id"] for entry in guardrail_entries if entry["met"] is None]
    if failed:
        warnings.append("Guardrail " + ", ".join(failed)
                        + " failed. That change is not acceptable on this evidence, whatever the average did.")
    if unknown:
        warnings.append("Guardrail " + ", ".join(unknown)
                        + " is unrecorded, so no change can be kept yet.")
    if interval and interval["zeroSpread"]:
        warnings.append("Every pair shows the same difference, so the interval has no width. "
                        "That is a property of the recorded resolution, not proof that the effect is exact.")
    if interval and interval["narrowerThanStep"]:
        warnings.append("The interval is narrower than the smallest step the recorded values can show. "
                        "Read it as a repeatable direction, not a precise size.")
    if design == "counterbalanced-pairs" and block_count == 1 and len(pairs) >= 2:
        warnings.append("All pairs came from one session. The interval describes within-session variation, "
                        "not behaviour across reboots.")
    if len(block_summaries) > 1:
        signs = {0 if block["meanEffect"] == 0 else (1 if block["meanEffect"] > 0 else -1)
                 for block in block_summaries}
        if len(signs) > 1:
            warnings.append("The direction of the difference was not the same in every session: "
                            + ", ".join(f"block {block['blockId']} {'+' if block['meanEffect'] >= 0 else ''}"
                                        f"{block['meanEffect']}" for block in block_summaries)
                            + ". Treat the pooled interval as a summary, not a guarantee.")
        if any(block["pairs"] < 2 for block in block_summaries):
            warnings.append("At least one session holds a single pair, which cannot show whether "
                            "the effect repeats there.")
    if evidence_label == "synthetic":
        warnings.append("Practice data: synthetic values show the arithmetic, not a machine result.")

    decision, decision_reason, decision_basis = "inconclusive", "interval-spans-margin", "interval"
    if evidence_label == "planned":
        decision, decision_reason, decision_basis = "insufficient-evidence", "not-recorded", "evidence"
    elif planned_runs:
        decision, decision_reason, decision_basis = "insufficient-evidence", "not-recorded", "evidence"
        warnings.append("Some runs are still marked planned. Record them, or mark them missing or "
                        "abandoned so the finished set is explicit.")
    elif not usable_runs:
        decision, decision_reason, decision_basis = "insufficient-evidence", "no-usable-runs", "evidence"
    elif states["a"] is None or states["b"] is None:
        decision, decision_reason, decision_basis = "insufficient-evidence", "one-state-missing", "evidence"
    elif not comparable:
        decision, decision_reason, decision_basis = "incomparable", reason, "condition"
    elif failed:
        decision, decision_reason, decision_basis = "degradation", "guardrail-failed", "guardrail"
    elif unknown:
        decision, decision_reason, decision_basis = "insufficient-evidence", "guardrail-unrecorded", "guardrail"
    elif design == "sequential-before-after":
        decision, decision_reason, decision_basis = ("insufficient-evidence",
                                                     "design-withholds-inference", "design")
    elif margin is None:
        decision, decision_reason, decision_basis = "insufficient-evidence", "no-margin", "evidence"
    elif interval is None:
        decision, decision_reason, decision_basis = "insufficient-evidence", "fewer-than-two-pairs", "evidence"
    elif interval["lower"] > margin:
        decision, decision_reason, decision_basis = "improvement", "interval-above-margin", "interval"
    elif interval["upper"] < -margin:
        decision, decision_reason, decision_basis = "degradation", "interval-below-margin", "interval"
    elif interval["lower"] >= -margin and interval["upper"] <= margin:
        decision, decision_reason, decision_basis = "equivalent", "interval-inside-margin", "interval"

    if design == "sequential-before-after":
        independence = {
            "unit": "individual run in one phase", "sessions": block_count, "inference": "withheld",
            "note": "Before and after a permanent change are two groups, not matched pairs. The summaries "
                    "are descriptive: nothing here isolates the part you changed from the time, patches and "
                    "background load that also moved.",
        }
    else:
        independence = {
            "unit": "matched pair", "sessions": block_count, "inference": "paired-t",
            "note": f"Independent unit: one matched pair. {block_count} session(s) contributed; pairs recorded "
                    "inside one session are not reboot-level observations.",
        }

    definition = document_conditions.get("metric.definition")
    return {
        "ok": True, "errors": errors, "warnings": warnings, "evidence": evidence_label,
        "design": design, "experimentId": experiment_id, "objective": objective, "factor": factor,
        "metric": {
            "id": metric_id, "unit": metric_unit, "direction": direction,
            "definition": definition if isinstance(definition, str) else "",
            "minimumWorthwhile": margin,
        },
        "comparability": {
            "comparable": comparable, "reason": reason, "matching": matching,
            "differing": differing, "unestablished": unestablished,
            "missingRequired": missing_required, "unstable": unstable, "declared": declared,
        },
        "states": states, "pairs": pairs, "blocks": block_summaries, "excluded": excluded,
        "delta": delta, "interval": interval,
        "resolution": {"decimals": decimals_of(usable_values), "observedStep": step},
        "guardrails": {"entries": guardrail_entries, "failed": failed, "unknown": unknown},
        "independence": independence,
        "counts": {"recorded": len(runs), "usable": len(usable_runs), "planned": len(planned_runs)},
        "decision": decision, "decisionReason": decision_reason, "decisionBasis": decision_basis,
    }


def format_number(value, unit, decimals=2):
    if value is None or not math.isfinite(value):
        return "Unavailable"
    text = f"{value:.{decimals}f}"
    if decimals:
        text = text.rstrip("0").rstrip(".")
    return f"{text} {unit}".strip()


def render(result):
    if not result["ok"]:
        return "The manifest cannot be compared yet:\n" + "\n".join(
            f"- {error}" for error in result["errors"])
    unit = result["metric"]["unit"]
    decimals = result["resolution"]["decimals"]

    def number(value):
        return format_number(value, unit, decimals)

    lines = [
        f"Matched-run comparison ({result['evidence']}, {result['design']})",
        f"Experiment: {result['experimentId']} — {result['objective']}",
        f"Metric: {result['metric']['id']} ({unit}), {result['metric']['direction']} is better",
        f"Decision: {result['decision']} ({result['decisionReason']}, based on {result['decisionBasis']})",
        "",
        "Descriptive summary of every usable run:",
    ]
    for label, state in (("A", result["states"]["a"]), ("B", result["states"]["b"])):
        if state is None:
            lines.append(f"  {label}: unavailable")
            continue
        lines.append(
            f"  {label}: {state['runs']} runs, mean {number(state['mean'])}, "
            f"sample SD {format_number(state['sd'], '', 3)}, "
            f"CV {format_number(state['cv'], '', 3)}, "
            f"range {number(state['min'])} to {number(state['max'])}")
    if result["pairs"]:
        lines.extend(["", "Matched pairs:"])
        for pair in result["pairs"]:
            lines.append(f"  {pair['pairId']} (block {pair['blockId']}): A {number(pair['a'])}, "
                         f"B {number(pair['b'])}, difference {number(pair['delta'])}, "
                         f"toward better {number(pair['effect'])}")
    if result["blocks"]:
        lines.extend(["", "Per-session summary:"])
        for block in result["blocks"]:
            lines.append(f"  block {block['blockId']}: {block['pairs']} pair(s), mean effect "
                         f"{number(block['meanEffect'])}, pair SD {format_number(block['sd'], '', 3)}")
    if result["delta"]:
        relative = result["delta"]["relative"]
        lines.extend(["", f"Paired differences: {result['delta']['n']} pair(s)",
                      f"Mean difference toward better: {number(result['delta']['mean'])}",
                      f"Median difference: {number(result['delta']['median'])}",
                      f"Pair-to-pair SD: {format_number(result['delta']['sd'], '', 3)}",
                      "Relative to the matched baseline: "
                      + (f"{relative * 100:.1f}%" if relative is not None else "unavailable")])
    if result["interval"]:
        lines.append(f"95% interval (df {result['interval']['df']}): "
                     f"{number(result['interval']['lower'])} to {number(result['interval']['upper'])}")
    else:
        lines.append("95% interval: unavailable for this design or this many pairs")
    lines.append(f"Chosen margin: {number(result['metric']['minimumWorthwhile'])}")
    lines.append(f"Conditions: {result['comparability']['reason']}")
    if result["comparability"]["matching"]:
        lines.append("  matched: " + ", ".join(result["comparability"]["matching"]))
    if result["comparability"]["differing"]:
        lines.append("  differ: " + "; ".join(
            f"{item['key']} {item['a']} ({item['aType']}) vs {item['b']} ({item['bType']})"
            + (" [declared]" if item["declared"] else "")
            for item in result["comparability"]["differing"]))
    if result["comparability"]["missingRequired"]:
        lines.append("  not established: " + ", ".join(result["comparability"]["missingRequired"]))
    if result["guardrails"]["entries"]:
        lines.append("Guardrails: " + "; ".join(
            f"{entry['id']} {entry['label']} = "
            + ("met" if entry["met"] is True else "failed" if entry["met"] is False else "unrecorded")
            for entry in result["guardrails"]["entries"]))
    if result["excluded"]:
        lines.append("Left out: " + "; ".join(f"{item['id']} ({item['reason']})"
                                              for item in result["excluded"]))
    lines.append("Independence: " + result["independence"]["note"])
    if result["warnings"]:
        lines.extend(["", "Before using this comparison:"]
                     + [f"- {item}" for item in result["warnings"]])
    lines.extend([
        "",
        "A wide interval is inconclusive, not proof of no effect. A small sample with no visible",
        "difference is not proof that a change did nothing. One scene and one machine are not a",
        "universal result.",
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
