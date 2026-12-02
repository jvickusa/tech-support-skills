"""Plan a balanced matched-run experiment for matched-runs-v1.

Prints a printable trial sheet, or a fillable manifest that compare-runs.py
accepts once each run has a recorded value. It never launches a benchmark,
changes a setting, or contacts the network.
"""
import argparse
import json
import math
import sys
from pathlib import Path

METHOD = "matched-runs-v1"
MAX_PAIRS = 24
MAX_BLOCKS = 12
MAX_GUARDRAILS = 10
MAX_BYTES = 64 * 1024
DESIGNS = ("counterbalanced-pairs", "sequential-before-after")
INDEPENDENCE = ("independent-units", "restart-scoped", "unconfirmed")


def fnv1a(value):
    """32-bit FNV-1a over UTF-8 bytes, matching the website implementation."""
    result = 2166136261
    for byte in value.encode("utf-8"):
        result ^= byte
        result = (result * 16777619) & 0xFFFFFFFF
    return result


class Order:
    def __init__(self, seed):
        self.state = fnv1a(seed) or 1

    def next(self, bound):
        self.state = (self.state * 1664525 + 1013904223) & 0xFFFFFFFF
        return (self.state * bound) // 4294967296


def _number_text(value):
    """Match JavaScript String(number) in the identity string the website hashes."""
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if float(value) == int(value):
        return str(int(value))
    return repr(value)


def _text(value, field, limit, errors):
    if not isinstance(value, str) or not value.strip():
        errors.append(f"{field} is required.")
        return ""
    trimmed = value.strip()
    if len(trimmed) > limit:
        errors.append(f"{field} must be {limit} characters or fewer.")
    return trimmed


def _count(value, field, low, high, errors):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        errors.append(f"{field} must be a whole number from {low} to {high}.")
        return low
    return value


def plan_runs(source):
    """Return {"ok": bool, "plan": dict|None, "errors": [...]}."""
    errors = []
    if not isinstance(source, dict):
        return {"ok": False, "plan": None, "errors": ["The plan must be an object."]}
    objective = _text(source.get("objective"), "Objective", 200, errors)
    factor = _text(source.get("factorName"), "Factor name", 60, errors)
    state_a = _text(source.get("stateA"), "State A label", 40, errors)
    state_b = _text(source.get("stateB"), "State B label", 40, errors)
    if state_a and state_b and state_a.lower() == state_b.lower():
        errors.append("State labels must differ.")
    pairs = _count(source.get("pairs"), "Pairs", 2, MAX_PAIRS, errors)
    blocks = _count(source.get("blocks"), "Blocks", 1, min(MAX_BLOCKS, pairs), errors)
    seed = _text(source.get("seed"), "Order seed", 80, errors)
    metric_id = _text(source.get("metricId"), "Metric name", 40, errors)
    metric_unit = _text(source.get("metricUnit"), "Metric unit", 20, errors)
    direction = source.get("direction")
    if direction not in ("higher", "lower"):
        errors.append('Metric direction must be "higher" or "lower".')
        direction = None
    margin = source.get("minimumWorthwhile")
    if margin is not None:
        if isinstance(margin, bool) or not isinstance(margin, (int, float)) \
                or not math.isfinite(margin) or margin <= 0:
            errors.append("The minimum worthwhile change must be a positive number, or left empty.")
    design = source.get("design", "counterbalanced-pairs")
    if design not in DESIGNS:
        errors.append('Design must be "counterbalanced-pairs" or "sequential-before-after".')
    independence = source.get("independence", "unconfirmed")
    if independence not in INDEPENDENCE:
        errors.append("Independence must be one of " + ", ".join(INDEPENDENCE) + ".")
    guardrails = []
    raw_guardrails = source.get("guardrails") or []
    if not isinstance(raw_guardrails, list) or len(raw_guardrails) > MAX_GUARDRAILS:
        errors.append(f"Guardrails must be a list of at most {MAX_GUARDRAILS} entries.")
    else:
        for item in raw_guardrails:
            if not isinstance(item, str) or not item.strip():
                continue
            if len(item.strip()) > 80:
                errors.append("Each guardrail must be 80 characters or fewer.")
            else:
                guardrails.append(item.strip())
    if errors:
        return {"ok": False, "plan": None, "errors": errors}

    order = Order(seed)
    orders = ["AB" if index < math.ceil(pairs / 2) else "BA" for index in range(pairs)]
    if design == "counterbalanced-pairs":
        for index in range(len(orders) - 1, 0, -1):
            swap = order.next(index + 1)
            orders[index], orders[swap] = orders[swap], orders[index]

    runs = []
    if design == "counterbalanced-pairs":
        for pair, sequence in enumerate(orders):
            for offset, state in enumerate(sequence):
                runs.append({
                    "id": f"p{pair + 1}{state.lower()}",
                    "pairId": f"p{pair + 1}",
                    "blockId": (pair % blocks) + 1,
                    "sequence": offset + 1,
                    "state": state,
                    "label": state_a if state == "A" else state_b,
                    "status": "planned",
                    "metrics": {},
                })
    else:
        for state in ("A", "B"):
            for row in range(1, pairs + 1):
                runs.append({
                    "id": f"s{row}{state.lower()}",
                    "blockId": ((row - 1) % blocks) + 1,
                    "sequence": 1,
                    "state": state,
                    "label": state_a if state == "A" else state_b,
                    "status": "planned",
                    "metrics": {},
                })

    plan = {
        "method": METHOD,
        "design": design,
        "experimentId": format(fnv1a("|".join([
            objective, factor, state_a, state_b, metric_id, metric_unit, direction,
            "none" if margin is None else _number_text(margin),
            design, str(pairs), str(blocks), " | ".join(guardrails), seed,
        ])), "08x"),
        "independence": independence,
        "objective": objective,
        "factor": {"name": factor, "a": state_a, "b": state_b},
        "primaryMetric": {"id": metric_id, "unit": metric_unit, "direction": direction,
                          "minimumWorthwhile": margin},
        "guardrails": [{"id": f"g{index + 1}", "label": label, "met": None}
                       for index, label in enumerate(guardrails)],
        "orderSeed": seed,
        "pairs": pairs,
        "blocks": blocks,
        "runs": runs,
        "order": "".join(run["state"] for run in runs),
        "blockOrder": ",".join(str(run["blockId"]) for run in runs),
        "sheet": sheet_lines(objective, factor, state_a, state_b, pairs, blocks, seed,
                             metric_id, metric_unit, direction, margin, guardrails, design, orders),
    }
    return {"ok": True, "plan": plan, "errors": []}


def sheet_lines(objective, factor, state_a, state_b, pairs, blocks, seed,
                metric_id, metric_unit, direction, margin, guardrails, design, orders):
    margin_text = "not set" if margin is None else f"{margin} {metric_unit}"
    lines = [
        f"Matched trial sheet ({METHOD})",
        f"Objective: {objective}",
        f"Factor: {factor}",
        f"A = {state_a}; B = {state_b}",
        f"Primary metric: {metric_id} ({metric_unit}), {direction} is better",
        f"Minimum worthwhile change: {margin_text}",
        f"Order seed: {seed}",
    ]
    if guardrails:
        lines.append("Guardrails: " + "; ".join(guardrails))
    if design == "sequential-before-after":
        lines.append(f"Design: {pairs} captures in each state, {blocks} session(s), before then after")
        lines.extend(["", "These rows are not pairs. Record every A capture before the change and every B",
                      "capture after it, in the same scene. The summary is descriptive, so do not",
                      "expect a decision.", ""])
        for row in range(1, pairs + 1):
            block = ((row - 1) % blocks) + 1
            lines.append(f"Row {row} · Block {block} · {state_a} ____ · {state_b} ____")
    else:
        lines.append(f"Design: {pairs} matched pairs in {blocks} block(s)")
        lines.extend(["", "Run this order, one pair at a time. Record one summary per run.", ""])
        for index, sequence in enumerate(orders):
            block = (index % blocks) + 1
            steps = " then ".join(state_a if state == "A" else state_b for state in sequence)
            lines.append(f"Pair {index + 1} · Block {block} · {steps} · value A ____ · value B ____")
    lines.extend(["", "Restore the changed setting after the trial and record the verified final state."])
    return lines


def to_manifest(plan):
    return {
        "schemaVersion": 1,
        "kind": "matched-run-manifest",
        "method": plan["method"],
        "evidence": "planned",
        "design": plan["design"],
        "experimentId": plan["experimentId"],
        "objective": plan["objective"],
        "factor": plan["factor"],
        "primaryMetric": plan["primaryMetric"],
        "guardrails": plan["guardrails"],
        "independence": plan["independence"],
        "conditions": {},
        "comparisonScope": "single-change",
        "declaredChanges": [],
        "orderSeed": plan["orderSeed"],
        "pairs": plan["pairs"] if plan["design"] == "counterbalanced-pairs" else 0,
        "blocks": plan["blocks"],
        "runs": plan["runs"],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Plan a matched-run experiment; never runs it.")
    parser.add_argument("--objective", required=True)
    parser.add_argument("--factor", required=True, dest="factor_name")
    parser.add_argument("--a", required=True, dest="state_a")
    parser.add_argument("--b", required=True, dest="state_b")
    parser.add_argument("--pairs", type=int, default=6)
    parser.add_argument("--blocks", type=int, default=1)
    parser.add_argument("--seed", required=True)
    parser.add_argument("--metric", default="averageFps", dest="metric_id")
    parser.add_argument("--unit", default="fps")
    parser.add_argument("--direction", default="higher", choices=["higher", "lower"])
    parser.add_argument("--margin", type=float, default=None)
    parser.add_argument("--guardrail", action="append", default=[], dest="guardrails")
    parser.add_argument("--design", default="counterbalanced-pairs", choices=list(DESIGNS))
    parser.add_argument("--independence", default="unconfirmed", choices=list(INDEPENDENCE))
    parser.add_argument("--json", action="store_true", help="Print the plan as JSON.")
    parser.add_argument("--out", help="Write the fillable manifest to this path.")
    parser.add_argument("--force", action="store_true", help="Replace an existing --out file.")
    args = parser.parse_args(argv)

    result = plan_runs({
        "objective": args.objective, "factorName": args.factor_name,
        "stateA": args.state_a, "stateB": args.state_b, "pairs": args.pairs,
        "blocks": args.blocks, "seed": args.seed, "metricId": args.metric_id,
        "metricUnit": args.unit, "direction": args.direction,
                    "minimumWorthwhile": args.margin, "guardrails": args.guardrails,
            "design": args.design, "independence": args.independence,
        })
    if not result["ok"]:
        for error in result["errors"]:
            print(error, file=sys.stderr)
        return 2

    plan = result["plan"]
    if args.out:
        target = Path(args.out)
        if target.exists() and not args.force:
            print(f"{target} exists; pass --force to replace it.", file=sys.stderr)
            return 2
        payload = json.dumps(to_manifest(plan), indent=2, ensure_ascii=False) + "\n"
        if len(payload.encode("utf-8")) > MAX_BYTES:
            print("The manifest is larger than the supported size.", file=sys.stderr)
            return 2
        target.write_text(payload, encoding="utf-8")
        print(f"Wrote {target}. Add one value per run and set its status to ok before comparing.")
    if args.json:
        print(json.dumps(plan, indent=2, ensure_ascii=False))
    elif not args.out:
        print("\n".join(plan["sheet"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
