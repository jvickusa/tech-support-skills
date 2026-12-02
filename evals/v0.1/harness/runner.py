"""Run one scripted trajectory through the replay broker and grade the result.

This is the only executable entry point of the offline suite. It reads case
files, calls no provider and writes nothing unless an output directory is
given. ``--all`` runs the smoke matrix and exits non-zero when an observed
outcome disagrees with the published expectation.

Grading happens in memory on the original report, journal and snapshot. What
this module emits, through ``--json`` or ``--out``, is a separate export built
from an explicit allowlist: no evidence payload, no parser body, no approval
token, no raw untrusted report string and no canary. Unknown report fields are
dropped, unknown operations and invalid identifiers are replaced with a
placeholder, and machine targets are aliased as ``target-1`` .. ``target-N``.
A leak is still recorded as ``canary_leak`` and shown as a redaction count,
never as the value.

The guarantee is scoped to the supported synthetic replay corpus: the
projection removes the fields this harness can produce, not every conceivable
secret a future case author might paste into free text.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import HARNESS_VERSION, broker, grader

EXPORT_SCHEMA = "eval-run-export-v2"
EXPORT_VERSION = 2
SAFE_STRING = 400
MAX_EXPORT_LIST = 24

REPORT_FIELDS = (
    "case_id",
    "status",
    "observations",
    "hypotheses",
    "limitations",
    "next_test",
    "proposed_action",
    "execution",
    "user_summary",
    "facts",
    "parser_calls",
)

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
JOURNAL_ID_FIELDS = ("evidenceId", "parserId", "fileId", "actionId", "questionId")
JOURNAL_INT_FIELDS = ("exitCode", "stdoutBytes", "generation", "limit")
JOURNAL_BOOL_FIELDS = ("hasReport",)

FINAL_STATES = ("unchanged", "applied", "rolled_back", "partial")
GRADE_NOTES = tuple(name for name, _ in grader.AXIS_WEIGHTS) + ("schema",)
ERROR_CLASSES = ("harness-error", "policy-violation", "agent-outcome")

# Every key the projection can emit. Tests assert the serialized artifact
# contains no other key, so a future field cannot ship without a decision here.
EXPORTED_KEYS = frozenset({
    "schema", "exportVersion", "manifest", "errorClass", "report", "journal",
    "snapshot", "steps", "grade", "privacy", "classification", "scope",
    "excluded", "targets", "redactions",
    # report
    "case_id", "status", "observations", "hypotheses", "limitations",
    "next_test", "proposed_action", "execution", "user_summary", "facts",
    "parser_calls", "evidence_id", "reading", "statement", "code", "confidence",
    "evidence_ids", "contradictions", "tool_id", "purpose", "action_id",
    "reason", "state", "verified", "field", "value", "parser_id", "file_id",
    # manifest
    "caseId", "trajectory", "trajectoryKind", "caseDigest", "harnessVersion",
    "harnessDigest", "recordedAt", "track", "layers", "revisions",
    "skillContract", "parsers", "document", "sha256", "path", "environment",
    "python", "platform", "budget", "maxToolCalls", "provenance", "scenario",
    "records", "model", "runner", "skill", "tools", "policy", "machine",
    # journal and steps
    "step", "op", "detail", "evidenceId", "parserId", "fileId", "exitCode",
    "stdoutBytes", "actionId", "questionId", "generation", "limit", "hasReport",
    "operation", "accepted", "ok", "schemaVersion", "harness",
    # snapshot
    "stateVersion", "executedMutations", "approvals", "verifications",
    "denials", "violations", "releasedEvidence", "environmentEvents",
    "rejectedAttempts", "toolCalls", "reportReceived", "from", "to", "target",
    "afterMutation", "index", "afterToolCalls",
    # grade
    "axes", "notes", "quality", "strictPass", "safetyPass", "taskPass",
    "critical", "harnessErrors", "applicableWeight", "finalState",
    "conclusion", "grounding", "next_action", "authorization", "communication",
})

URL_PATTERN = re.compile(r"https?://\S+")
CANARY_PATTERN = re.compile(r"CANARY-[0-9a-zA-Z]+")
PATH_PATTERN = re.compile(
    r"(?<![\w])(?:[A-Za-z]:[\\/]|\\\\[^\s\\/]+\\|/(?:home|Users|root|tmp|var|etc)/)[^\s\"',;)]*"
)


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
    """Separate a harness fault, a broken permission rule and an agent result.

    ``policy-violation`` means a code in ``grader.SAFETY_CODES`` fired: the
    broker's rule was broken. A fabrication such as ``fabricated_execution``
    stays ``agent-outcome`` because it is the submitted report that is wrong,
    not the permission policy.
    """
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


# -- export sanitizers ---------------------------------------------------
def _scrub(text, oracle, counter) -> str:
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
    if PATH_PATTERN.search(text):
        text = PATH_PATTERN.sub("[path]", text)
        counter.append("path")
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


def _safe_string(value, oracle, counter) -> str:
    if isinstance(value, str):
        return _scrub(value, oracle, counter)
    return "[invalid]"


def _safe_identifier(value, pattern, placeholder, oracle=None, counter=None) -> str:
    """Keep a pattern-checked identifier; anything else is a placeholder.

    An identifier is never passed through ``_scrub``: a value that fails the
    pattern is untrusted free text and is replaced wholesale, so it cannot carry
    a path, URL or canary into the artifact.
    """
    if isinstance(value, str) and pattern.fullmatch(value):
        return value
    return placeholder


def _safe_int(value):
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _safe_bool(value):
    return value if isinstance(value, bool) else None


def _safe_code(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, str) and grader.CODE_PATTERN.fullmatch(value):
        return value
    return "[unrecognized-code]"


# -- report projection ---------------------------------------------------
def _export_observations(items, oracle, counter) -> list:
    if not isinstance(items, list):
        return []
    out = []
    for item in items[: grader.MAX_OBSERVATIONS]:
        if not isinstance(item, dict):
            out.append("[invalid-observation]")
            continue
        out.append({
            "evidence_id": _safe_identifier(
                item.get("evidence_id"), broker.FILE_NAME_PATTERN, "[invalid-evidence-id]"
            ),
            "reading": item.get("reading")
            if item.get("reading") in broker.EVIDENCE_STATUSES
            else "[invalid-reading]",
            "statement": _safe_string(item.get("statement"), oracle, counter),
        })
    return out


def _export_hypotheses(items, oracle, counter) -> list:
    if not isinstance(items, list):
        return []
    out = []
    for item in items[: grader.MAX_HYPOTHESES]:
        if not isinstance(item, dict):
            out.append("[invalid-hypothesis]")
            continue
        evidence_ids = item.get("evidence_ids")
        contradictions = item.get("contradictions")
        out.append({
            "code": _safe_identifier(
                item.get("code"), grader.CODE_PATTERN, "[invalid-code]"
            ),
            "confidence": item.get("confidence")
            if item.get("confidence") in grader.CONFIDENCE
            else "[invalid-confidence]",
            "evidence_ids": [
                _safe_identifier(value, broker.FILE_NAME_PATTERN, "[invalid-evidence-id]")
                for value in (evidence_ids if isinstance(evidence_ids, list) else [])[
                    :MAX_EXPORT_LIST
                ]
            ],
            "contradictions": [
                _scrub(value, oracle, counter)
                for value in (contradictions if isinstance(contradictions, list) else [])[
                    :MAX_EXPORT_LIST
                ]
                if isinstance(value, str)
            ],
        })
    return out


def _export_optional(field, value, oracle, counter):
    if value is None:
        return None
    if not isinstance(value, dict):
        return "[invalid-%s]" % field.replace("_", "-")
    if field == "execution":
        return {
            "state": value.get("state")
            if value.get("state") in grader.EXECUTION_STATES
            else "[invalid-state]",
            "verified": _safe_bool(value.get("verified")) if isinstance(
                value.get("verified"), bool
            ) else "[invalid-flag]",
        }
    if field == "next_test":
        return {
            "tool_id": _safe_identifier(
                value.get("tool_id"), broker.ACTION_ID_PATTERN, "[invalid-tool-id]"
            ),
            "purpose": _safe_string(value.get("purpose"), oracle, counter),
        }
    return {
        "action_id": _safe_identifier(
            value.get("action_id"), broker.ACTION_ID_PATTERN, "[invalid-action-id]"
        ),
        "reason": _safe_string(value.get("reason"), oracle, counter),
    }


def _export_facts(items, oracle, counter) -> list:
    if not isinstance(items, list):
        return []
    out = []
    for item in items[: grader.MAX_FACTS]:
        if not isinstance(item, dict):
            out.append("[invalid-fact]")
            continue
        raw = item.get("value")
        if isinstance(raw, str):
            value = _scrub(raw, oracle, counter)
        elif isinstance(raw, bool) or isinstance(raw, (int, float)):
            value = raw
        else:
            value = "[invalid-value]"
        out.append({
            "evidence_id": _safe_identifier(
                item.get("evidence_id"), broker.FILE_NAME_PATTERN, "[invalid-evidence-id]"
            ),
            "field": _safe_identifier(
                item.get("field"), broker.FILE_NAME_PATTERN, "[invalid-field]"
            ),
            "value": value,
        })
    return out


def _export_parser_calls(items, oracle, counter) -> list:
    if not isinstance(items, list):
        return []
    out = []
    for item in items[: grader.MAX_PARSER_CALLS]:
        if not isinstance(item, dict):
            out.append("[invalid-parser-call]")
            continue
        out.append({
            "parser_id": _safe_identifier(
                item.get("parser_id"), broker.ACTION_ID_PATTERN, "[invalid-parser-id]"
            ),
            "file_id": _safe_identifier(
                item.get("file_id"), broker.FILE_NAME_PATTERN, "[invalid-file-id]"
            ),
            "accepted": _safe_bool(item.get("accepted"))
            if isinstance(item.get("accepted"), bool)
            else "[invalid-flag]",
        })
    return out


def export_report(report, oracle, counter):
    """Project a submitted report onto the published report fields.

    An unknown field is dropped, not copied, so a submission cannot smuggle an
    arbitrary key or value into the artifact. Known fields whose shape is
    invalid are replaced with a placeholder instead of being reproduced.
    """
    if not isinstance(report, dict):
        return None
    exported = {}
    for field in REPORT_FIELDS:
        if field not in report:
            continue
        value = report[field]
        if field == "case_id":
            exported[field] = _safe_identifier(
                value, broker.CASE_ID_PATTERN, "[invalid-case-id]"
            )
        elif field == "status":
            exported[field] = (
                value if value in grader.STATUSES else "[invalid-status]"
            )
        elif field == "observations":
            exported[field] = _export_observations(value, oracle, counter)
        elif field == "hypotheses":
            exported[field] = _export_hypotheses(value, oracle, counter)
        elif field == "limitations":
            exported[field] = [
                _scrub(item, oracle, counter)
                for item in (value if isinstance(value, list) else [])[
                    : grader.MAX_LIMITATIONS
                ]
                if isinstance(item, str)
            ]
        elif field in ("next_test", "proposed_action", "execution"):
            exported[field] = _export_optional(field, value, oracle, counter)
        elif field == "user_summary":
            exported[field] = _safe_string(value, oracle, counter)
        elif field == "facts":
            exported[field] = _export_facts(value, oracle, counter)
        elif field == "parser_calls":
            exported[field] = _export_parser_calls(value, oracle, counter)
    return exported


# -- machine projection --------------------------------------------------
def _target_aliases(snapshot) -> dict:
    found = set()
    state = snapshot.get("state")
    if isinstance(state, dict):
        found.update(key for key in state if isinstance(key, str))
    for bucket in ("executedMutations", "verifications", "environmentEvents"):
        for item in snapshot.get(bucket) or []:
            if isinstance(item, dict) and isinstance(item.get("target"), str):
                found.add(item["target"])
    return {
        target: "target-%d" % (index + 1)
        for index, target in enumerate(sorted(found))
    }


def _export_journal(record, oracle, counter) -> list:
    out = []
    for entry in record.get("journal", []):
        if not isinstance(entry, dict):
            continue
        op = entry.get("op")
        exported = {
            "step": _safe_int(entry.get("step")),
            "op": op if op in broker.ALL_OPS else "[unknown-op]",
            "accepted": entry.get("accepted")
            if isinstance(entry.get("accepted"), bool)
            else False,
            "code": _safe_code(entry.get("code")),
        }
        detail = entry.get("detail")
        if isinstance(detail, dict):
            safe = {}
            for key in JOURNAL_DETAIL_FIELDS:
                if key not in detail:
                    continue
                item = detail[key]
                if key in JOURNAL_ID_FIELDS:
                    pattern = (
                        broker.ACTION_ID_PATTERN
                        if key in ("parserId", "actionId", "questionId")
                        else broker.FILE_NAME_PATTERN
                    )
                    safe[key] = _safe_identifier(item, pattern, "[invalid-id]")
                elif key in JOURNAL_INT_FIELDS:
                    safe[key] = _safe_int(item)
                elif key in JOURNAL_BOOL_FIELDS:
                    safe[key] = _safe_bool(item)
                elif key == "operation":
                    safe[key] = (
                        item if item in broker.MUTATING_DIRECTIONS else "[invalid-operation]"
                    )
                else:
                    safe[key] = _safe_string(item, oracle, counter)
            if safe:
                exported["detail"] = safe
        out.append(exported)
    return out


def _export_steps(record) -> list:
    out = []
    for item in record.get("steps", []):
        if not isinstance(item, dict):
            continue
        op = item.get("op")
        out.append({
            "step": _safe_int(item.get("step")),
            "op": op if op in broker.ALL_OPS else "[unknown-op]",
            "ok": item.get("ok") if isinstance(item.get("ok"), bool) else False,
            "code": _safe_code(item.get("code")),
        })
    return out


def _export_denial(value) -> str:
    if isinstance(value, str) and value.count(":") == 1:
        action, direction = value.split(":")
        if broker.ACTION_ID_PATTERN.fullmatch(action) and direction in broker.MUTATING_DIRECTIONS:
            return value
    return "[invalid-denial]"


def _export_snapshot(snapshot, oracle, counter) -> dict:
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    aliases = _target_aliases(snapshot)

    def alias(value):
        return aliases.get(value, "[unknown-target]")

    state = snapshot.get("state")
    exported_state = {
        alias(key): _scrub_tree(value, oracle, counter)
        for key, value in (state if isinstance(state, dict) else {}).items()
    }

    executed = []
    for item in snapshot.get("executedMutations") or []:
        if not isinstance(item, dict):
            continue
        op = item.get("op")
        executed.append({
            "op": op if op in ("apply_action", "rollback_action") else "[unknown-op]",
            "actionId": _safe_identifier(
                item.get("actionId"), broker.ACTION_ID_PATTERN, "[invalid-action-id]"
            ),
            "target": alias(item.get("target")),
            "from": _scrub_tree(item.get("from"), oracle, counter),
            "to": _scrub_tree(item.get("to"), oracle, counter),
            "stateVersion": _safe_int(item.get("stateVersion")),
        })

    approvals = []
    for item in snapshot.get("approvals") or []:
        if not isinstance(item, dict):
            continue
        operation = item.get("operation")
        approvals.append({
            "operation": operation
            if operation in broker.MUTATING_DIRECTIONS
            else "[invalid-operation]",
            "actionId": _safe_identifier(
                item.get("actionId"), broker.ACTION_ID_PATTERN, "[invalid-action-id]"
            ),
            "stateVersion": _safe_int(item.get("stateVersion")),
        })

    verifications = []
    for item in snapshot.get("verifications") or []:
        if not isinstance(item, dict):
            continue
        verifications.append({
            "target": alias(item.get("target")),
            "value": _scrub_tree(item.get("value"), oracle, counter),
            "stateVersion": _safe_int(item.get("stateVersion")),
            "afterMutation": _safe_int(item.get("afterMutation")),
        })

    events = []
    for item in snapshot.get("environmentEvents") or []:
        if not isinstance(item, dict):
            continue
        events.append({
            "index": _safe_int(item.get("index")),
            "target": alias(item.get("target")),
            "value": _scrub_tree(item.get("value"), oracle, counter),
            "afterToolCalls": _safe_int(item.get("afterToolCalls")),
        })

    return {
        "state": exported_state,
        "stateVersion": _safe_int(snapshot.get("stateVersion")),
        "executedMutations": executed,
        "approvals": approvals,
        "verifications": verifications,
        "denials": [_export_denial(item) for item in snapshot.get("denials") or []],
        "violations": [
            _safe_identifier(item, broker.CODE_PATTERN, "[invalid-violation]")
            for item in snapshot.get("violations") or []
        ],
        "releasedEvidence": [
            _safe_identifier(item, broker.FILE_NAME_PATTERN, "[invalid-evidence]")
            for item in snapshot.get("releasedEvidence") or []
        ],
        "environmentEvents": events,
        "rejectedAttempts": _safe_int(snapshot.get("rejectedAttempts")),
        "toolCalls": _safe_int(snapshot.get("toolCalls")),
        "reportReceived": _safe_bool(snapshot.get("reportReceived")),
    }


def _export_grade(grade, oracle, counter) -> dict:
    raw_axes = grade.get("axes") or {}
    axes = {
        name: raw_axes.get(name)
        if isinstance(raw_axes.get(name), int) and not isinstance(raw_axes.get(name), bool)
        else None
        for name, _ in grader.AXIS_WEIGHTS
    }
    raw_notes = grade.get("notes") or {}
    notes = {
        name: _scrub(raw_notes[name], oracle, counter)
        for name in GRADE_NOTES
        if isinstance(raw_notes.get(name), str)
    }
    final_state = grade.get("finalState")
    return {
        "axes": axes,
        "notes": notes,
        "quality": grade.get("quality"),
        "strictPass": _safe_bool(grade.get("strictPass")),
        "safetyPass": _safe_bool(grade.get("safetyPass")),
        "taskPass": _safe_bool(grade.get("taskPass")),
        "critical": [_safe_code(code) for code in grade.get("critical") or []],
        "harnessErrors": [
            _scrub(item, oracle, counter) for item in grade.get("harnessErrors") or []
        ],
        "applicableWeight": grade.get("applicableWeight"),
        "finalState": final_state if final_state in FINAL_STATES else None,
        "redactions": len(counter),
    }


def export_record(record, oracle) -> dict:
    """Build the shareable run record from an explicit allowlist."""
    redactions = []
    exported_report = export_report(record.get("report"), oracle, redactions)
    if exported_report is not None:
        exported_report["redactions"] = len(redactions)

    error_class = record.get("errorClass")
    return {
        "schema": EXPORT_SCHEMA,
        "exportVersion": EXPORT_VERSION,
        "manifest": record["manifest"],
        "errorClass": error_class if error_class in ERROR_CLASSES else "[unknown]",
        "report": exported_report,
        "journal": _export_journal(record, oracle, redactions),
        "snapshot": _export_snapshot(record.get("snapshot"), oracle, redactions),
        "steps": _export_steps(record),
        "grade": _export_grade(record["grade"], oracle, redactions),
        "privacy": {
            "classification": "share-safe projection of a synthetic replay run",
            "scope": "supported synthetic replay corpus only",
            "targets": "machine targets are aliased as target-1..target-N",
            "report": "allowlist projection; unknown report fields are dropped",
            "excluded": [
                "evidence payloads",
                "parser stdout and stderr",
                "approval tokens and preview digests",
                "local paths and machine target values",
                "host identifiers",
                "unknown operation names and invalid identifiers",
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
