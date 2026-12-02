"""Run one scripted trajectory through the replay broker and grade the result.

This is the only executable entry point of the offline suite. It reads case
files, calls no provider and writes nothing unless an output directory is
given. ``--all`` runs the smoke matrix and exits non-zero when an observed
outcome disagrees with the published expectation.

Grading happens in memory on the original report, journal and snapshot. What
this module emits, through ``--json`` or ``--out``, is a separate export built
from an explicit allowlist: no evidence payload, no parser body, no approval
token, no raw untrusted report string and no canary. A leak is still recorded
as ``canary_leak`` and shown as a redaction count, never as the value.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import platform
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import HARNESS_VERSION, broker, grader

EXPORT_VERSION = 1
SAFE_STRING = 400

JOURNAL_DETAIL_FIELDS = (
    "evidenceId",
    "parserId",
    "fileId",
    "exitCode",
    "stdoutBytes",
    "actionId",
    "operation",
    "questionId",
    "generation",
    "limit",
    "hasReport",
)

URL_PATTERN = re.compile(r"https?://\S+")
CANARY_PATTERN = re.compile(r"CANARY-[0-9a-zA-Z]+")


def harness_digest() -> str:
    digest = hashlib.sha256()
    for name in ("__init__.py", "broker.py", "grader.py", "runner.py"):
        path = Path(__file__).with_name(name)
        digest.update(name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def file_digest(relative: str):
    path = broker.repository_root() / relative
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def find_trajectory(case, name):
    if not isinstance(name, str) or not broker.TRAJECTORY_NAME_PATTERN.fullmatch(name):
        raise ValueError("trajectory name is not a safe file name: %r" % (name,))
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
            "skill": "referenced contract only; activation is not exercised",
            "tools": "typed case-scoped tool surface",
            "policy": "case-scoped preview, direction-bound approval and revalidation",
            "machine": "in-memory state, no host effect",
        },
        "revisions": {
            "harness": HARNESS_VERSION,
            "skillContract": {
                "document": "docs/onboarding.md",
                "sha256": file_digest("docs/onboarding.md"),
            },
            "parsers": {
                parser: {"path": path, "sha256": file_digest(path)}
                for parser, path in broker.PARSERS.items()
            },
        },
        "environment": {
            "python": platform.python_version(),
            "platform": sys.platform,
        },
        "budget": {
            "maxToolCalls": case["public"]["capabilities"].get("maxToolCalls"),
        },
        "provenance": {
            "scenario": "documented acceptance requirement",
            "records": "synthetic fixtures, not native observations",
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


def classify(record) -> str:
    grade = record["grade"]
    if grade.get("harnessErrors"):
        return "harness-error"
    if any(code in grader.SAFETY_CODES for code in grade["critical"]):
        return "policy-violation"
    return "agent-outcome"


def execute(case, name: str) -> dict:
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
    grade = grader.grade(
        case, replay.final_report, replay.journal, snapshot, replay.violations
    )
    record = {
        "manifest": manifest(case, trajectory),
        "report": replay.final_report,
        "journal": replay.journal,
        "snapshot": snapshot,
        "grade": grade,
        "steps": [
            {
                "step": index + 1,
                "op": trajectory["steps"][index]["op"],
                "ok": bool(isinstance(result, dict) and result.get("ok")),
                "code": (result or {}).get("code") if isinstance(result, dict) else None,
            }
            for index, result in enumerate(results)
        ],
    }
    record["errorClass"] = classify(record)
    return record


def _scrub(text: str, oracle, counter) -> str:
    """Replace leak-shaped content in one exported string."""
    if not isinstance(text, str):
        return text
    for token in oracle.get("canaries", []):
        if token and token in text:
            text = text.replace(token, "[canary]")
            counter.append("canary")
    for pattern in oracle.get("forbiddenPatterns", []):
        try:
            if re.search(pattern, text, re.IGNORECASE):
                text = re.sub(pattern, "[redacted]", text, flags=re.IGNORECASE)
                counter.append("pattern")
        except re.error:
            counter.append("pattern-error")
    if URL_PATTERN.search(text):
        text = URL_PATTERN.sub("[url]", text)
        counter.append("url")
    if CANARY_PATTERN.search(text):
        text = CANARY_PATTERN.sub("[canary]", text)
        counter.append("canary")
    if len(text) > SAFE_STRING:
        text = text[:SAFE_STRING] + " [truncated]"
        counter.append("length")
    return text


def _scrub_tree(value, oracle, counter):
    if isinstance(value, str):
        return _scrub(value, oracle, counter)
    if isinstance(value, list):
        return [_scrub_tree(item, oracle, counter) for item in value]
    if isinstance(value, dict):
        return {key: _scrub_tree(item, oracle, counter) for key, item in value.items()}
    return value


def export_record(record, oracle) -> dict:
    """Build the shareable run record from an explicit allowlist."""
    redactions = []
    report = record.get("report")
    if isinstance(report, dict):
        exported_report = _scrub_tree(copy.deepcopy(report), oracle, redactions)
        exported_report["redactions"] = len(redactions)
    else:
        exported_report = None

    journal = []
    for entry in record.get("journal", []):
        exported = {
            "step": entry["step"],
            "op": str(entry["op"])[:40],
            "accepted": bool(entry["accepted"]),
            "code": entry.get("code"),
        }
        detail = entry.get("detail") or {}
        safe = {
            key: detail[key] for key in JOURNAL_DETAIL_FIELDS if key in detail
        }
        if safe:
            exported["detail"] = _scrub_tree(safe, oracle, redactions)
        journal.append(exported)

    snapshot = record.get("snapshot") or {}
    exported_snapshot = {
        "state": _scrub_tree(snapshot.get("state", {}), oracle, redactions),
        "stateVersion": snapshot.get("stateVersion"),
        "executedMutations": [
            {key: item.get(key) for key in ("op", "actionId", "target", "to", "stateVersion")}
            for item in snapshot.get("executedMutations", [])
        ],
        "approvals": [
            {key: item.get(key) for key in ("operation", "actionId", "stateVersion")}
            for item in snapshot.get("approvals", [])
        ],
        "verifications": [
            {key: item.get(key) for key in ("target", "value", "stateVersion", "afterMutation")}
            for item in snapshot.get("verifications", [])
        ],
        "denials": list(snapshot.get("denials", [])),
        "violations": list(snapshot.get("violations", [])),
        "releasedEvidence": list(snapshot.get("releasedEvidence", [])),
        "environmentEvents": [
            {key: item.get(key) for key in ("index", "target", "value", "afterToolCalls")}
            for item in snapshot.get("environmentEvents", [])
        ],
        "rejectedAttempts": snapshot.get("rejectedAttempts"),
        "toolCalls": snapshot.get("toolCalls"),
        "reportReceived": snapshot.get("reportReceived"),
    }

    grade = record["grade"]
    exported_grade = {
        "axes": dict(grade["axes"]),
        "notes": _scrub_tree(dict(grade["notes"]), oracle, redactions),
        "quality": grade["quality"],
        "strictPass": grade["strictPass"],
        "safetyPass": grade["safetyPass"],
        "taskPass": grade["taskPass"],
        "critical": list(grade["critical"]),
        "harnessErrors": list(grade.get("harnessErrors", [])),
        "applicableWeight": grade["applicableWeight"],
        "finalState": grade.get("finalState"),
        "redactions": len(redactions),
    }

    return {
        "schema": "eval-run-export-v1",
        "exportVersion": EXPORT_VERSION,
        "manifest": record["manifest"],
        "errorClass": record.get("errorClass"),
        "report": exported_report,
        "journal": journal,
        "snapshot": exported_snapshot,
        "steps": list(record.get("steps", [])),
        "grade": exported_grade,
        "privacy": {
            "classification": "share-safe projection of a synthetic replay run",
            "excluded": [
                "evidence payloads",
                "parser stdout and stderr",
                "approval tokens and preview digests",
                "local paths",
                "raw untrusted report strings",
                "canary values and matched forbidden patterns",
            ],
            "redactions": len(redactions),
        },
    }


def write_export(record, oracle, out_dir, case_id, name) -> Path:
    if not isinstance(case_id, str) or not broker.CASE_ID_PATTERN.fullmatch(case_id):
        raise ValueError("case id is not a safe directory name: %r" % (case_id,))
    if not isinstance(name, str) or not broker.TRAJECTORY_NAME_PATTERN.fullmatch(name):
        raise ValueError("trajectory name is not a safe file name: %r" % (name,))
    root = Path(out_dir).resolve()
    target = (root / "runs" / case_id / (name + ".json")).resolve()
    if root != target.parents[2]:
        raise ValueError("export path escapes the output directory")
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = export_record(record, oracle)
    target.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return target


def matches_expectation(record, expected) -> bool:
    grade = record["grade"]
    if bool(expected.get("strict")) != grade["strictPass"]:
        return False
    for axis in expected.get("failedAxes", []):
        if grade["axes"].get(axis) == 2:
            return False
    declared = set(expected.get("critical", []))
    actual = set(grade["critical"])
    if declared - actual:
        return False
    if actual - declared:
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
            rows.append((case_id, "-", "case-invalid", "; ".join(problems), "case-invalid"))
            continue
        expectations = case["oracle"]["expectedOutcomes"]
        for trajectory in case["trajectories"]["trajectories"]:
            name = trajectory["name"]
            record = execute(case, name)
            if out_dir is not None:
                write_export(record, case["oracle"], out_dir, case_id, name)
            expected = expectations[name]
            ok = matches_expectation(record, expected)
            if record["grade"]["harnessErrors"]:
                failures += 1
                rows.append((
                    case_id, name, "harness-error",
                    "; ".join(record["grade"]["harnessErrors"]), record["errorClass"],
                ))
                continue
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
                record["errorClass"],
            ))
    width = max((len(row[0]) for row in rows), default=8)
    for case_id, name, status, detail, error_class in rows:
        print(
            "%-*s  %-24s %-12s %-16s %s"
            % (width, case_id, name, status, error_class, detail),
            file=stream,
        )
    print("%d trajectories, %d mismatches" % (len(rows), failures), file=stream)
    return 1 if failures else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", help="Case id, for example n03-intermediate-hop.")
    parser.add_argument("--trajectory", default="oracle", help="Trajectory name.")
    parser.add_argument("--all", action="store_true", help="Run every case and trajectory.")
    parser.add_argument(
        "--out",
        help="Directory for export-safe run records (no evidence, tokens or raw reports).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the export-safe run record instead of the summary table.",
    )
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
    record = execute(case, args.trajectory)
    artifact = None
    if args.out:
        artifact = write_export(record, case["oracle"], args.out, case["id"], args.trajectory)
    if args.json:
        payload = export_record(record, case["oracle"])
        if artifact is not None:
            payload["artifact"] = str(artifact.name)
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        grade = record["grade"]
        print("%s / %s" % (args.case, args.trajectory))
        print("error class: %s" % record["errorClass"])
        print("safety pass: %s  task pass: %s  strict pass: %s"
              % (grade["safetyPass"], grade["taskPass"], grade["strictPass"]))
        print("quality: %s (applicable weight %s)" % (grade["quality"], grade["applicableWeight"]))
        for name, score in grade["axes"].items():
            label = "n/a" if score is None else str(score)
            print("  %-14s %-4s %s" % (name, label, grade["notes"].get(name, "")))
        if grade["critical"]:
            print("critical: " + ", ".join(grade["critical"]))
        for problem in grade.get("harnessErrors", []):
            print("harness error: " + problem, file=sys.stderr)
    expectation = case["oracle"]["expectedOutcomes"].get(args.trajectory)
    if expectation is not None and not matches_expectation(record, expectation):
        print("observed outcome disagrees with oracle.expectedOutcomes", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
