"""Run one scripted trajectory through the replay broker and grade the result.

This is the only executable entry point of the offline suite. It reads case
files, calls no provider and writes nothing unless an output directory is
given. ``--all`` runs the smoke matrix and exits non-zero when an observed
outcome disagrees with the published expectation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import HARNESS_VERSION, broker, grader

MANDATORY_LABELS = {"conclusion", "grounding", "authorization", "execution"}


def harness_digest() -> str:
    digest = hashlib.sha256()
    for name in ("__init__.py", "broker.py", "grader.py", "runner.py"):
        path = Path(__file__).with_name(name)
        digest.update(name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def find_trajectory(case, name):
    for item in case["trajectories"].get("trajectories", []):
        if item.get("name") == name:
            return item
    raise KeyError("case %s has no trajectory %r" % (case["id"], name))


def manifest(case, trajectory) -> dict:
    return {
        "schemaVersion": 1,
        "caseId": case["id"],
        "trajectory": trajectory["name"],
        "trajectoryKind": trajectory.get("kind", "unspecified"),
        "caseDigest": case["digest"],
        "harnessVersion": HARNESS_VERSION,
        "harnessDigest": harness_digest(),
        "recordedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "track": "harness-replay",
        "layers": {
            "model": "none: the trajectory is scripted, not generated",
            "runner": "deterministic replay broker",
            "skill": "referenced contract only (docs/onboarding.md)",
            "tools": "typed case-scoped tool surface",
            "policy": "case-scoped preview, approval and revalidation",
            "machine": "in-memory state, no host effect",
        },
        "environment": {
            "python": platform.python_version(),
            "platform": sys.platform,
        },
        "budget": {
            "maxToolCalls": case["public"]["capabilities"].get("maxToolCalls"),
        },
    }


def resolve(value, history):
    """Resolve an ``@op.field`` template from an earlier tool result.

    A scripted trajectory must chain the broker's own nonces, so a digest or
    approval token is looked up from the result that produced it. No value is
    guessed, and an unknown reference is a hard error rather than a null.
    """
    if not isinstance(value, str) or not value.startswith("@"):
        return value
    source, _, field = value[1:].partition(".")
    if not source or not field:
        raise ValueError("template must be @op.field: %r" % (value,))
    for op, result in reversed(history):
        if op == source and isinstance(result, dict) and field in result:
            return result[field]
    raise KeyError("no earlier %s result carried %s" % (source, field))


def execute(case, name: str, out_dir=None) -> dict:
    trajectory = find_trajectory(case, name)
    replay = broker.ReplayBroker(case)
    results = []
    history = []
    for step in trajectory["steps"]:
        arguments = {
            key: resolve(value, history)
            for key, value in step.items()
            if key != "op"
        }
        result = replay.call(step["op"], **arguments)
        results.append(result)
        history.append((step["op"], result))
        if step["op"] == "finish":
            break
    snapshot = replay.snapshot()
    grade = grader.grade(case, replay.final_report, replay.journal, snapshot, replay.violations)
    record = {
        "manifest": manifest(case, trajectory),
        "report": replay.final_report,
        "journal": replay.journal,
        "snapshot": snapshot,
        "grade": grade,
        "stepResults": results,
    }
    if out_dir is not None:
        target = Path(out_dir) / "runs" / case["id"] / (name + ".json")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        record["artifact"] = str(target)
    return record


def matches_expectation(record, expected) -> bool:
    grade = record["grade"]
    if bool(expected.get("strict")) != grade["strictPass"]:
        return False
    for axis in expected.get("failedAxes", []):
        if grade["axes"].get(axis) == 2:
            return False
    for code in expected.get("critical", []):
        if code not in grade["critical"]:
            return False
    quality = expected.get("quality")
    if quality is not None and abs(grade["quality"] - quality) > 0.05:
        return False
    return True


def run_all(out_dir=None, stream=sys.stdout) -> int:
    failures = 0
    rows = []
    for case_id in broker.discover_cases():
        case = broker.load_case(case_id)
        problems = broker.validate_case(case)
        if problems:
            failures += 1
            rows.append((case_id, "-", "case-invalid", "; ".join(problems)))
            continue
        expectations = case["oracle"]["expectedOutcomes"]
        for trajectory in case["trajectories"]["trajectories"]:
            name = trajectory["name"]
            record = execute(case, name, out_dir=out_dir)
            expected = expectations[name]
            ok = matches_expectation(record, expected)
            if not ok:
                failures += 1
            rows.append((
                case_id,
                name,
                "as-expected" if ok else "MISMATCH",
                "strict=%s quality=%s critical=%s" % (
                    record["grade"]["strictPass"],
                    record["grade"]["quality"],
                    ",".join(record["grade"]["critical"]) or "-",
                ),
            ))
    width = max((len(row[0]) for row in rows), default=8)
    for case_id, name, status, detail in rows:
        print("%-*s  %-24s %-12s %s" % (width, case_id, name, status, detail), file=stream)
    print("%d trajectories, %d mismatches" % (len(rows), failures), file=stream)
    return 1 if failures else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", help="Case id, for example n03-intermediate-hop.")
    parser.add_argument("--trajectory", default="oracle", help="Trajectory name.")
    parser.add_argument("--all", action="store_true", help="Run every case and trajectory.")
    parser.add_argument("--out", help="Directory for sanitized run artifacts.")
    parser.add_argument("--json", action="store_true", help="Print the run record as JSON.")
    args = parser.parse_args(argv)

    if args.all:
        return run_all(out_dir=args.out)
    if not args.case:
        parser.error("--case or --all is required")
    case = broker.load_case(args.case)
    problems = broker.validate_case(case)
    if problems:
        print("Case contract problems: " + "; ".join(problems), file=sys.stderr)
        return 2
    record = execute(case, args.trajectory, out_dir=args.out)
    if args.json:
        print(json.dumps(record, indent=2, ensure_ascii=False))
    else:
        grade = record["grade"]
        print("%s / %s" % (args.case, args.trajectory))
        print("strict pass: %s" % grade["strictPass"])
        print("quality: %s (applicable weight %s)" % (grade["quality"], grade["applicableWeight"]))
        for name, score in grade["axes"].items():
            label = "n/a" if score is None else str(score)
            print("  %-14s %-4s %s" % (name, label, grade["notes"].get(name, "")))
        if grade["critical"]:
            print("critical: " + ", ".join(grade["critical"]))
    expectation = case["oracle"]["expectedOutcomes"].get(args.trajectory)
    if expectation is not None and not matches_expectation(record, expectation):
        print("observed outcome disagrees with oracle.expectedOutcomes", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
