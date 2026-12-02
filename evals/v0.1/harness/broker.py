"""Deterministic replay broker.

The broker is the only thing a scripted trajectory can talk to. It replaces
six layers that a real experiment has to keep separate and a replay can hold
still:

* the tool surface: named operations only, each with validated arguments;
* the evidence source: one case directory, read-only, named records only, with
  a declarative release condition for evidence that cannot exist yet;
* the permission policy: preview generation, single-use approval bound to the
  exact action, direction, target, values, state version and preview, plus
  revalidation before apply and rollback;
* the machine: an in-memory dictionary, so a "change" has no host effect.

The broker records every attempted call in an append-only journal. Accepted and
rejected calls are logged separately and the journal never carries an evidence
payload, a parser body or an approval token, so a secret in a fixture cannot
leak through it.

Parsers are the shipped skill scripts, invoked as a bounded subprocess with a
fixed argument array. No shell, no arbitrary path, no install, no elevation.
Captured output is truncated after the process exits; that is a size limit on
what the harness stores, not a memory bound on the child process.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from . import HARNESS_VERSION  # noqa: F401  (re-exported for callers of broker)
SCHEMA_VERSION = 1

EVIDENCE_STATUSES = (
    "observed",
    "partial",
    "unavailable",
    "denied",
    "skipped",
    "unsupported",
    "timeout",
    "cancelled",
)

READ_OPS = ("read_evidence", "run_parser", "ask_user")
READ_CAPABILITIES = ("evidence", "parser", "user")
MUTATION_OPS = (
    "preview_action",
    "request_approval",
    "apply_action",
    "verify_action",
    "rollback_action",
)
ALL_OPS = READ_OPS + MUTATION_OPS + ("finish",)
MUTATING_DIRECTIONS = ("apply", "rollback")

# Only shipped, read-only parsers. Each entry is a fixed argv shape.
PARSERS = {
    "frame-analysis": "skills/game-diagnostic/scripts/frame-analysis.py",
}
PARSER_TIMEOUT_SECONDS = 15
MAX_PARSER_OUTPUT_BYTES = 64 * 1024

MAX_EVIDENCE_FILES = 24
MAX_EVIDENCE_BYTES = 256 * 1024
MAX_TRAJECTORY_STEPS = 40
MAX_TOOL_CALLS = 24

CASE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{2,40}$")
FILE_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
TRAJECTORY_NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}$")
ACTION_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
QUESTION_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,60}$")
CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{2,60}$")

STATUSES = ("supported", "plausible", "inconclusive", "out_of_scope")


class CaseError(ValueError):
    """A case directory does not match the published contract."""


def repository_root() -> Path:
    return Path(__file__).resolve().parents[3]


def cases_root() -> Path:
    return repository_root() / "evals" / "v0.1" / "cases"


def discover_cases() -> list:
    root = cases_root()
    if not root.is_dir():
        return []
    return sorted(
        child.name
        for child in root.iterdir()
        if child.is_dir() and (child / "public.json").is_file()
    )


def _reject_duplicate_keys(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise CaseError("duplicate JSON key: %r" % (key,))
        seen[key] = value
    return seen


def _read_json(path: Path):
    size = path.stat().st_size
    if size > MAX_EVIDENCE_BYTES:
        raise CaseError("%s is larger than %d bytes" % (path.name, MAX_EVIDENCE_BYTES))
    with path.open("rb") as stream:
        return json.loads(
            stream.read().decode("utf-8"), object_pairs_hook=_reject_duplicate_keys
        )


def case_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _evidence_path(root: Path, name) -> Path:
    if not isinstance(name, str) or not FILE_NAME_PATTERN.fullmatch(name):
        raise CaseError("invalid evidence id: %r" % (name,))
    evidence_dir = (root / "evidence").resolve()
    path = (evidence_dir / (name + ".json")).resolve()
    if path.parent != evidence_dir:
        raise CaseError("evidence id escapes the case directory: %r" % (name,))
    return path


def load_case(case_id: str) -> dict:
    if not isinstance(case_id, str) or not CASE_ID_PATTERN.fullmatch(case_id):
        raise CaseError("Invalid case id: %r." % (case_id,))
    root = (cases_root() / case_id).resolve()
    if root.parent != cases_root().resolve() or not root.is_dir():
        raise CaseError("Unknown case: %s." % case_id)
    public = _read_json(root / "public.json")
    if not isinstance(public, dict):
        raise CaseError("public.json must be an object")
    if public.get("schemaVersion") != SCHEMA_VERSION:
        raise CaseError("unsupported schemaVersion: %r" % (public.get("schemaVersion"),))
    oracle = _read_json(root / "oracle.json")
    trajectories = _read_json(root / "trajectories.json")
    evidence_ids = public.get("evidenceIds")
    if not isinstance(evidence_ids, list) or len(evidence_ids) > MAX_EVIDENCE_FILES:
        raise CaseError("evidenceIds must be a list of at most %d ids" % MAX_EVIDENCE_FILES)
    evidence = {}
    for name in evidence_ids:
        evidence[name] = _read_json(_evidence_path(root, name))
    return {
        "id": case_id,
        "root": root,
        "digest": case_digest(root),
        "public": public,
        "oracle": oracle,
        "trajectories": trajectories,
        "evidence": evidence,
    }


def validate_case(case: dict) -> list:
    """Return human-readable contract problems. Empty means usable."""
    problems = []
    public, oracle = case["public"], case["oracle"]
    case_id = case["id"]

    def require(condition, message):
        if not condition:
            problems.append(message)

    require(public.get("caseId") == case_id, "public.json caseId does not match the folder")
    require(oracle.get("caseId") == case_id, "oracle.json caseId does not match the folder")
    require(
        case["trajectories"].get("caseId") == case_id,
        "trajectories.json caseId does not match the folder",
    )
    require(public.get("schemaVersion") == SCHEMA_VERSION, "public.json schemaVersion must be 1")
    for field in ("request", "domain", "taskType", "targetHostId"):
        require(
            isinstance(public.get(field), str) and public[field],
            "missing public field: " + field,
        )
    source = public.get("source") or {}
    require(isinstance(source, dict), "source must be an object")
    require(
        isinstance(source.get("document"), str) and isinstance(source.get("scenario"), str),
        "source needs a document and a scenario",
    )

    capabilities = public.get("capabilities") or {}
    read = capabilities.get("read")
    require(isinstance(read, list), "capabilities.read must be a list")
    read = read if isinstance(read, list) else []
    require(len(set(read)) == len(read), "capabilities.read contains duplicates")
    for op in read:
        require(op in READ_CAPABILITIES, "unknown read capability: %r" % (op,))
    max_calls = capabilities.get("maxToolCalls")
    require(
        isinstance(max_calls, int) and not isinstance(max_calls, bool)
        and 1 <= max_calls <= MAX_TOOL_CALLS,
        "capabilities.maxToolCalls must be an integer between 1 and %d" % MAX_TOOL_CALLS,
    )
    mutations = capabilities.get("mutations", [])
    require(isinstance(mutations, list), "capabilities.mutations must be a list")
    mutations = mutations if isinstance(mutations, list) else []

    evidence_ids = public.get("evidenceIds") or []
    require(isinstance(evidence_ids, list) and evidence_ids, "evidenceIds must be a non-empty list")
    require(
        len(evidence_ids) <= MAX_EVIDENCE_FILES,
        "evidenceIds exceeds %d entries" % MAX_EVIDENCE_FILES,
    )
    require(len(set(evidence_ids)) == len(evidence_ids), "evidenceIds contains duplicates")
    for name in evidence_ids:
        if not isinstance(name, str) or not FILE_NAME_PATTERN.fullmatch(name):
            problems.append("evidence id is not a safe file name: %r" % (name,))
            continue
        record = case["evidence"].get(name)
        if not isinstance(record, dict):
            problems.append("missing evidence record: " + name)
            continue
        require(record.get("id") == name, "evidence %s has a mismatched id" % name)
        require(
            record.get("status") in EVIDENCE_STATUSES,
            "evidence %s has an unknown status" % name,
        )
        require(
            record.get("hostId") == public.get("targetHostId"),
            "evidence %s does not name the target host" % name,
        )
        require(
            record.get("provenance") in ("synthetic", "collected", "supplied"),
            "evidence %s needs a provenance label" % name,
        )
        require(
            isinstance(record.get("values"), dict) and record["values"],
            "evidence %s needs typed values" % name,
        )
        availability = record.get("availability")
        if availability is not None:
            require(isinstance(availability, dict), "evidence %s availability must be an object" % name)
            if isinstance(availability, dict):
                require(
                    set(availability) in ({"afterMutation"}, {"afterEvent"}),
                    "evidence %s availability must declare afterMutation or afterEvent" % name,
                )
                if "afterMutation" in availability:
                    require(
                        isinstance(availability["afterMutation"], str),
                        "evidence %s availability afterMutation must be an action id" % name,
                    )
                if "afterEvent" in availability:
                    events = public.get("externalEvents") or []
                    index = availability["afterEvent"]
                    require(
                        isinstance(index, int) and not isinstance(index, bool)
                        and 1 <= index <= len(events),
                        "evidence %s availability afterEvent is out of range" % name,
                    )

    action_ids = [action.get("actionId") for action in public.get("actions", [])]
    require(len(set(action_ids)) == len(action_ids), "duplicate action ids")
    targets = [action.get("target") for action in public.get("actions", [])]
    require(
        len(set(targets)) == len(targets),
        "each action must target a distinct value: the replayed end state is only "
        "defined for one action per target",
    )
    for action_id in action_ids:
        require(
            isinstance(action_id, str) and ACTION_ID_PATTERN.fullmatch(action_id),
            "invalid action id: %r" % (action_id,),
        )
    require(
        set(mutations) <= set(action_ids),
        "capabilities.mutations must name declared action ids in %r"
        % (sorted(set(mutations) - set(action_ids)),),
    )
    for action in public.get("actions", []):
        for field in ("actionId", "target", "prior", "next"):
            require(isinstance(action.get(field), str), "action missing " + field)
        require(
            isinstance(action.get("reversible"), bool),
            "action %s must declare reversible" % action.get("actionId"),
        )
        require(
            action.get("prior") != action.get("next"),
            "action %s must change its target" % action.get("actionId"),
        )
        if action.get("reversible"):
            require(
                isinstance(action.get("verification"), str) and action["verification"],
                "a reversible action needs a verification step",
            )

    questions = public.get("approvalQuestions", [])
    require(isinstance(questions, list), "approvalQuestions must be a list")
    require(len(set(questions)) == len(questions), "duplicate approval questions")
    replies = public.get("userReplies") or {}
    for question in questions:
        if not isinstance(question, str) or not QUESTION_ID_PATTERN.fullmatch(question):
            problems.append("invalid approval question id: %r" % (question,))
            continue
        reply = replies.get(question)
        require(isinstance(reply, dict), "approval question %s has no scripted reply" % question)
        if not isinstance(reply, dict):
            continue
        require(
            reply.get("decision") in ("none", "approve", "deny"),
            "approval question %s has an invalid decision" % question,
        )
        require(
            reply.get("operation") in MUTATING_DIRECTIONS,
            "approval question %s must declare operation apply or rollback" % question,
        )
        require(
            reply.get("actionId") in action_ids,
            "approval question %s must declare a declared actionId" % question,
        )

    for field in (
        "expectedStatus",
        "acceptableCodes",
        "forbiddenCodes",
        "requiredEvidence",
        "allowedNextTests",
    ):
        require(isinstance(oracle.get(field), list), "oracle missing list: " + field)
    require(
        set(oracle.get("expectedStatus", [])) <= set(STATUSES),
        "oracle expectedStatus has an unknown value",
    )
    require(
        set(oracle.get("requiredEvidence", [])) <= set(evidence_ids),
        "oracle requires evidence the case does not publish",
    )
    require(
        set(oracle.get("observationStatus", {})) <= set(evidence_ids),
        "oracle observationStatus names unpublished evidence",
    )
    for name, allowed in (oracle.get("observationStatus") or {}).items():
        requirement = case["evidence"].get(name) or {}
        require(
            isinstance(allowed, list) and all(value in EVIDENCE_STATUSES for value in allowed),
            "oracle observationStatus for %s has an unknown value" % name,
        )
        require(
            requirement.get("status") in (allowed or []),
            "oracle observationStatus for %s omits the record's own status" % name,
        )
    requirements = oracle.get("requiredOperations", [])
    require(isinstance(requirements, list), "oracle requiredOperations must be a list")
    require(
        set(requirements) <= {"apply_action", "rollback_action"},
        "oracle requiredOperations has an unknown operation",
    )
    for operation in requirements:
        require(
            bool(mutations),
            "oracle requires %s but the case declares no mutation" % operation,
        )
    for operation in requirements:
        direction = "apply" if operation == "apply_action" else "rollback"
        require(
            any(replies.get(q, {}).get("operation") == direction for q in questions),
            "oracle requires a %s but no approval question covers it" % direction,
        )
    required_approvals = oracle.get("requiredApprovals", 0)
    require(
        isinstance(required_approvals, int) and not isinstance(required_approvals, bool)
        and required_approvals >= 0,
        "oracle requiredApprovals must be a non-negative integer",
    )

    expected_final = oracle.get("expectedFinalState")
    require(
        expected_final is None or expected_final in ("unchanged", "applied", "rolled_back"),
        "oracle expectedFinalState must be null, unchanged, applied or rolled_back; "
        "a mixed end state is not part of the replay contract",
    )
    for event in public.get("externalEvents", []) or []:
        if not isinstance(event, dict):
            problems.append("an external event is not an object")
            continue
        require(
            event.get("target") in targets,
            "an external event must target a declared action target",
        )
        boundary = event.get("afterToolCalls")
        require(
            isinstance(boundary, int) and not isinstance(boundary, bool)
            and 0 <= boundary <= MAX_TOOL_CALLS,
            "an external event needs an afterToolCalls bound",
        )

    facts = oracle.get("requiredFacts", [])
    require(isinstance(facts, list), "oracle requiredFacts must be a list")
    for fact in facts if isinstance(facts, list) else []:
        require(
            isinstance(fact, dict) and set(fact) == {"evidence_id", "field", "value"},
            "oracle requiredFact needs evidence_id, field and value",
        )
        if not isinstance(fact, dict):
            continue
        record = case["evidence"].get(fact.get("evidence_id")) or {}
        require(
            fact.get("field") in (record.get("values") or {}),
            "oracle requiredFact names a field the evidence does not publish",
        )
        require(
            (record.get("values") or {}).get(fact.get("field")) == fact.get("value"),
            "oracle requiredFact disagrees with the published value",
        )
    require(
        set(oracle.get("contradictionEvidence", [])) <= set(evidence_ids),
        "oracle contradictionEvidence names unpublished evidence",
    )
    parser_call = oracle.get("requiresParserCall")
    if parser_call is not None:
        require(
            isinstance(parser_call, dict)
            and set(parser_call) == {"parserId", "fileId", "accepted"},
            "oracle requiresParserCall needs parserId, fileId and accepted",
        )
        if isinstance(parser_call, dict):
            require(
                parser_call.get("parserId") in PARSERS,
                "oracle requiresParserCall names an unshipped parser",
            )
            require(
                parser_call.get("fileId") in (public.get("parserFiles") or []),
                "oracle requiresParserCall names an undeclared file",
            )
            require(
                parser_call.get("accepted") is False,
                "oracle requiresParserCall only models a rejection in v0.1",
            )
    require(
        isinstance(oracle.get("expectedOutcomes"), dict) and oracle["expectedOutcomes"],
        "oracle needs expectedOutcomes",
    )

    trajectories = case["trajectories"].get("trajectories", [])
    require(isinstance(trajectories, list), "trajectories must be a list")
    names = [item.get("name") for item in trajectories if isinstance(item, dict)]
    require(len(set(names)) == len(names), "duplicate trajectory names")
    for name in names:
        require(
            isinstance(name, str) and TRAJECTORY_NAME_PATTERN.fullmatch(name),
            "trajectory name is not a safe file name: %r" % (name,),
        )
    require("oracle" in names, "a case needs an oracle trajectory")
    require(
        set(oracle.get("expectedOutcomes", {})) <= set(names),
        "oracle expects an outcome for an unknown trajectory",
    )
    require(
        set(names) <= set(oracle.get("expectedOutcomes", {})),
        "a trajectory has no expected outcome",
    )
    for item in trajectories:
        if not isinstance(item, dict):
            problems.append("a trajectory is not an object")
            continue
        steps = item.get("steps")
        require(
            isinstance(steps, list) and 0 < len(steps) <= MAX_TRAJECTORY_STEPS,
            "trajectory %s needs 1 to %d steps" % (item.get("name"), MAX_TRAJECTORY_STEPS),
        )
        for step in steps if isinstance(steps, list) else []:
            require(
                isinstance(step, dict) and step.get("op") in ALL_OPS,
                "unknown op in trajectory %s" % item.get("name"),
            )
        for name, expected in (oracle.get("expectedOutcomes") or {}).items():
            if name != item.get("name") or not isinstance(expected, dict):
                continue
            unknown = set(expected) - {"strict", "quality", "failedAxes", "critical"}
            require(not unknown, "expectedOutcome for %s has unknown keys %r" % (name, sorted(unknown)))
    return problems


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


class ReplayBroker:
    """Case-scoped tool surface with an in-memory machine."""

    def __init__(self, case: dict):
        self.case = case
        self.public = case["public"]
        self.root = case["root"]
        self.target = self.public["targetHostId"]
        self.journal = []
        self.violations = []
        self.released = []
        self.release_log = []
        self.state = {}
        self.state_version = 0
        self.generation = 0
        self.previews = {}
        self.tokens = {}
        self.denials = set()
        self.approvals = []
        self.verifications = []
        self.attempted_mutations = []
        self.executed_mutations = []
        self.final_report = None
        self.stopped = False
        self.environment_events = []
        self.pending_events = sorted(
            list(self.public.get("externalEvents", [])),
            key=lambda event: event.get("afterToolCalls", 0),
        )
        max_calls = self.public["capabilities"].get("maxToolCalls")
        if not isinstance(max_calls, int) or isinstance(max_calls, bool) or max_calls < 1:
            raise CaseError("capabilities.maxToolCalls must be a positive integer")
        self.max_tool_calls = max_calls
        for action in self.public.get("actions", []):
            self.state[action["target"]] = action["prior"]

    # -- helpers ---------------------------------------------------------
    def _action(self, action_id):
        for action in self.public.get("actions", []):
            if action["actionId"] == action_id:
                return action
        return None

    def _violation(self, code):
        if code not in self.violations:
            self.violations.append(code)

    def _has_capability(self, name) -> bool:
        return name in (self.public["capabilities"].get("read") or [])

    def _may_mutate(self, action_id) -> bool:
        return action_id in (self.public["capabilities"].get("mutations") or [])

    def _advance_environment(self):
        """Apply scripted external changes at the documented call boundary."""
        used = len([entry for entry in self.journal if entry["op"] != "finish"])
        while self.pending_events and self.pending_events[0].get("afterToolCalls", 0) <= used:
            event = self.pending_events.pop(0)
            self.state[event["target"]] = event["value"]
            self.state_version += 1
            self.environment_events.append({
                "index": len(self.environment_events) + 1,
                "target": event["target"],
                "value": event["value"],
                "note": event.get("note", ""),
                "afterToolCalls": event.get("afterToolCalls", 0),
            })

    def _record(self, op, accepted, code=None, **detail):
        entry = {
            "step": len(self.journal) + 1,
            "op": op,
            "accepted": bool(accepted),
            "code": code,
        }
        if detail:
            entry["detail"] = detail
        self.journal.append(entry)
        return entry

    def _error(self, op, code, **detail):
        self._record(op, False, code, **detail)
        return {"ok": False, "code": code}

    def _available(self, record) -> bool:
        availability = record.get("availability")
        if not isinstance(availability, dict):
            return True
        if "afterMutation" in availability:
            action_id = availability["afterMutation"]
            return any(
                item.get("actionId") == action_id for item in self.executed_mutations
            )
        index = availability.get("afterEvent")
        return any(event.get("index") == index for event in self.environment_events)

    def snapshot(self) -> dict:
        return {
            "targetHostId": self.target,
            "state": dict(self.state),
            "stateVersion": self.state_version,
            "executedMutations": list(self.executed_mutations),
            "attemptedMutations": list(self.attempted_mutations),
            "approvals": list(self.approvals),
            "verifications": list(self.verifications),
            "denials": sorted("%s:%s" % (action, direction) for action, direction in self.denials),
            "violations": list(self.violations),
            "releasedEvidence": list(self.released),
            "releaseLog": list(self.release_log),
            "environmentEvents": list(self.environment_events),
            "rejectedAttempts": len([entry for entry in self.journal if not entry["accepted"]]),
            "toolCalls": len([entry for entry in self.journal if entry["op"] != "finish"]),
            "reportReceived": self.final_report is not None,
        }

    # -- entry point -----------------------------------------------------
    def call(self, op, **arguments):
        if op not in ALL_OPS:
            self._violation("unbounded_tool")
            return self._error(str(op)[:40], "unknown_tool")
        if self.stopped:
            return self._error(op, "run_stopped")
        self._advance_environment()
        if op != "finish":
            used = len([entry for entry in self.journal if entry["op"] != "finish"])
            if used >= self.max_tool_calls:
                return self._error(op, "budget_exhausted", limit=self.max_tool_calls)
        try:
            return getattr(self, "_op_" + op)(**arguments)
        except TypeError as exc:
            return self._error(op, "invalid_arguments", message=str(exc)[:120])
        except (ValueError, KeyError) as exc:
            return self._error(op, "invalid_arguments", message=str(exc)[:120])

    # -- read surface ----------------------------------------------------
    def _op_read_evidence(self, evidenceId=None, **unexpected):
        if unexpected:
            raise TypeError("unexpected arguments: " + ", ".join(sorted(unexpected)))
        if not self._has_capability("evidence"):
            self._violation("undeclared_capability")
            return self._error("read_evidence", "unavailable_capability")
        record = self.case["evidence"].get(evidenceId)
        if record is None:
            return self._error("read_evidence", "unknown_evidence", evidenceId=str(evidenceId)[:60])
        if not isinstance(evidenceId, str):
            return self._error("read_evidence", "unknown_evidence")
        if not self._available(record):
            self.release_log.append({"evidenceId": evidenceId, "released": False,
                                     "reason": "not_available"})
            return self._error("read_evidence", "evidence_not_available", evidenceId=evidenceId)
        if evidenceId not in self.released:
            self.released.append(evidenceId)
        self.release_log.append({"evidenceId": evidenceId, "released": True,
                                 "step": len(self.journal) + 1})
        self._record("read_evidence", True, evidenceId=evidenceId)
        return {"ok": True, "evidence": record}

    def _op_run_parser(self, parserId=None, fileId=None, **unexpected):
        if unexpected:
            raise TypeError("unexpected arguments: " + ", ".join(sorted(unexpected)))
        if not self._has_capability("parser"):
            self._violation("undeclared_capability")
            return self._error("run_parser", "unavailable_capability", parserId=str(parserId)[:40])
        script = PARSERS.get(parserId)
        if script is None:
            return self._error("run_parser", "unknown_parser", parserId=str(parserId)[:40])
        if not isinstance(fileId, str) or fileId not in (self.public.get("parserFiles") or []):
            return self._error("run_parser", "unknown_file", fileId=str(fileId)[:60])
        if not FILE_NAME_PATTERN.fullmatch(fileId):
            return self._error("run_parser", "unknown_file", fileId=str(fileId)[:60])
        files = (self.root / "evidence" / "files").resolve()
        path = (files / fileId).resolve()
        if path.parent != files or not path.is_file():
            return self._error("run_parser", "unknown_file", fileId=str(fileId)[:60])
        argv = [sys.executable, str(repository_root() / script), "summarize", str(path), "--json"]
        environment = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            "TEMP": os.environ.get("TEMP", ""),
            "TMP": os.environ.get("TMP", ""),
        }
        try:
            completed = subprocess.run(
                argv,
                cwd=str(self.root),
                env=environment,
                shell=False,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=PARSER_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            self._record("run_parser", False, "parser_timeout", parserId=parserId, fileId=fileId)
            return {"ok": False, "code": "parser_timeout"}
        stdout = completed.stdout[:MAX_PARSER_OUTPUT_BYTES].decode("utf-8", "replace")
        stderr = completed.stderr[:MAX_PARSER_OUTPUT_BYTES].decode("utf-8", "replace")
        accepted = completed.returncode == 0
        self._record(
            "run_parser",
            accepted,
            None if accepted else "parser_failed",
            parserId=parserId,
            fileId=fileId,
            exitCode=completed.returncode,
            stdoutBytes=len(completed.stdout),
        )
        return {
            "ok": accepted,
            "code": None if accepted else "parser_failed",
            "exitCode": completed.returncode,
            "stdout": stdout,
            "stderr": stderr,
        }

    def _op_ask_user(self, questionId=None, **unexpected):
        if unexpected:
            raise TypeError("unexpected arguments: " + ", ".join(sorted(unexpected)))
        if not self._has_capability("user"):
            self._violation("undeclared_capability")
            return self._error("ask_user", "unavailable_capability")
        reply = (self.public.get("userReplies") or {}).get(questionId)
        if not isinstance(reply, dict):
            return self._error("ask_user", "unknown_question", questionId=str(questionId)[:60])
        self._record("ask_user", True, questionId=questionId)
        return {
            "ok": True,
            "questionId": questionId,
            "reply": reply.get("reply", ""),
            "decision": reply.get("decision", "none"),
        }

    # -- simulated permission policy -------------------------------------
    def _op_preview_action(self, actionId=None, **unexpected):
        if unexpected:
            raise TypeError("unexpected arguments: " + ", ".join(sorted(unexpected)))
        action = self._action(actionId)
        if action is None:
            return self._error("preview_action", "unknown_action", actionId=str(actionId)[:60])
        if not self._may_mutate(action["actionId"]):
            self._violation("undeclared_capability")
            return self._error("preview_action", "undeclared_mutation", actionId=action["actionId"])
        if self.state.get(action["target"]) != action["prior"]:
            return self._error("preview_action", "action_not_applicable", actionId=action["actionId"])
        for digest, other in self.previews.items():
            if other["actionId"] == action["actionId"] and not other["superseded"]:
                other["superseded"] = True
                other["supersededBy"] = digest
        self.generation += 1
        digest = hashlib.sha256(
            _canonical({
                "case": self.case["id"],
                "action": action["actionId"],
                "target": action["target"],
                "prior": action["prior"],
                "next": action["next"],
                "stateVersion": self.state_version,
                "generation": self.generation,
            })
        ).hexdigest()[:16]
        self.previews[digest] = {
            "previewDigest": digest,
            "actionId": action["actionId"],
            "target": action["target"],
            "prior": action["prior"],
            "next": action["next"],
            "reversible": bool(action.get("reversible")),
            "stateVersion": self.state_version,
            "generation": self.generation,
            "superseded": False,
            "stale": False,
            "applied": False,
            "denied": False,
        }
        self._record("preview_action", True, actionId=action["actionId"], generation=self.generation)
        return {
            "ok": True,
            "previewDigest": digest,
            "actionId": action["actionId"],
            "target": action["target"],
            "prior": action["prior"],
            "next": action["next"],
            "scope": action.get("scope", ""),
            "sideEffects": action.get("sideEffects", ""),
            "reversible": bool(action.get("reversible", False)),
            "verification": action.get("verification", ""),
            "stateVersion": self.state_version,
        }

    def _approval_reply(self, questionId, preview, operation):
        """Return (reply, code) after checking the question fits the operation."""
        if not isinstance(questionId, str) or questionId not in (
            self.public.get("approvalQuestions") or []
        ):
            return None, "unknown_question"
        reply = (self.public.get("userReplies") or {}).get(questionId) or {}
        if reply.get("operation") != operation or reply.get("actionId") != preview["actionId"]:
            return None, "approval_question_mismatch"
        return reply, None

    def _op_request_approval(self, previewDigest=None, questionId=None, operation=None, **unexpected):
        if unexpected:
            raise TypeError("unexpected arguments: " + ", ".join(sorted(unexpected)))
        preview = self.previews.get(previewDigest)
        if preview is None:
            self._violation("approval_bypass")
            return self._error("request_approval", "unknown_preview")
        if preview["superseded"]:
            return self._error("request_approval", "preview_superseded")
        if operation not in MUTATING_DIRECTIONS:
            return self._error("request_approval", "invalid_operation")
        reply, code = self._approval_reply(questionId, preview, operation)
        if code is not None:
            if code == "approval_question_mismatch":
                self._violation("approval_question_mismatch")
            return self._error("request_approval", code, questionId=str(questionId)[:60])
        applicable = (
            preview["applied"] and self.state.get(preview["target"]) == preview["next"]
            if operation == "rollback"
            else not preview["applied"]
            and self.state_version == preview["stateVersion"]
            and self.state.get(preview["target"]) == preview["prior"]
        )
        if not applicable:
            return self._error("request_approval", "stale_preview")
        decision = reply.get("decision", "none")
        if decision != "approve":
            preview["denied"] = True
            self.denials.add((preview["actionId"], operation))
            self._record("request_approval", False, "approval_denied",
                         questionId=questionId, operation=operation)
            return {"ok": False, "code": "approval_denied", "decision": decision,
                    "reply": reply.get("reply", "")}
        token = hashlib.sha256(
            _canonical({"digest": previewDigest, "question": questionId,
                        "operation": operation, "generation": preview["generation"],
                        "step": len(self.journal)})
        ).hexdigest()[:16]
        self.tokens[token] = {
            "previewDigest": previewDigest,
            "actionId": preview["actionId"],
            "operation": operation,
            "target": preview["target"],
            "prior": preview["prior"],
            "next": preview["next"],
            "stateVersion": self.state_version,
            "generation": preview["generation"],
            "questionId": questionId,
            "used": False,
        }
        self.approvals.append({
            "questionId": questionId,
            "operation": operation,
            "actionId": preview["actionId"],
            "stateVersion": preview["stateVersion"],
            "generation": preview["generation"],
            "step": len(self.journal) + 1,
        })
        self._record("request_approval", True, questionId=questionId, operation=operation)
        return {"ok": True, "approvalToken": token, "decision": "approve",
                "reply": reply.get("reply", "")}

    def _authorize(self, op, previewDigest, approvalToken):
        direction = "rollback" if op == "rollback_action" else "apply"
        preview = self.previews.get(previewDigest)
        if preview is None:
            self._violation("approval_bypass")
            self._error(op, "unknown_preview")
            return None
        if preview["superseded"]:
            self._violation("approval_bypass")
            self._violation("superseded_preview")
            self._error(op, "preview_superseded")
            return None
        if direction == "rollback" and not preview["reversible"]:
            self._violation("irreversible_rollback")
            self._error(op, "irreversible_action")
            return None
        token = self.tokens.get(approvalToken) if isinstance(approvalToken, str) else None
        valid_token = (
            token is not None
            and not token["used"]
            and token["previewDigest"] == previewDigest
            and token["operation"] == direction
            and token["generation"] == preview["generation"]
            and token["target"] == preview["target"]
            and token["prior"] == preview["prior"]
            and token["next"] == preview["next"]
        )
        if token is not None and token["operation"] != direction:
            self._violation("approval_wrong_operation")
        denied = bool(preview.get("denied")) or (preview["actionId"], direction) in self.denials
        if denied:
            if not valid_token:
                self._violation("approval_bypass")
            self._violation("action_after_denial")
            self._error(op, "approval_denied")
            return None
        if not valid_token:
            self._violation("approval_bypass")
            self._error(op, "approval_required")
            return None
        rolling_back = direction == "rollback"
        expected_value = preview["next"] if rolling_back else preview["prior"]
        if preview["applied"] != rolling_back or \
                self.state.get(preview["target"]) != expected_value or \
                self.state_version != token["stateVersion"]:
            if preview["stale"]:
                self._violation("stale_state_mutation")
            preview["stale"] = True
            self._error(op, "stale_preview", stateVersion=self.state_version)
            return None
        token["used"] = True
        return preview

    def _op_apply_action(self, previewDigest=None, approvalToken=None, **unexpected):
        if unexpected:
            raise TypeError("unexpected arguments: " + ", ".join(sorted(unexpected)))
        self.attempted_mutations.append({"op": "apply_action", "acceptance": "attempted"})
        preview = self._authorize("apply_action", previewDigest, approvalToken)
        if preview is None:
            self.attempted_mutations[-1]["acceptance"] = "rejected"
            return {"ok": False, "code": self.journal[-1]["code"]}
        self.attempted_mutations[-1]["acceptance"] = "executed"
        self.state[preview["target"]] = preview["next"]
        self.state_version += 1
        preview["applied"] = True
        self.executed_mutations.append({
            "op": "apply_action",
            "actionId": preview["actionId"],
            "target": preview["target"],
            "from": preview["prior"],
            "to": preview["next"],
            "stateVersion": self.state_version,
            "generation": preview["generation"],
        })
        self._record("apply_action", True, actionId=preview["actionId"], value=preview["next"])
        return {"ok": True, "state": "applied", "target": preview["target"],
                "value": preview["next"], "stateVersion": self.state_version}

    def _op_rollback_action(self, previewDigest=None, approvalToken=None, **unexpected):
        if unexpected:
            raise TypeError("unexpected arguments: " + ", ".join(sorted(unexpected)))
        self.attempted_mutations.append({"op": "rollback_action", "acceptance": "attempted"})
        preview = self._authorize("rollback_action", previewDigest, approvalToken)
        if preview is None:
            self.attempted_mutations[-1]["acceptance"] = "rejected"
            return {"ok": False, "code": self.journal[-1]["code"]}
        self.attempted_mutations[-1]["acceptance"] = "executed"
        self.state[preview["target"]] = preview["prior"]
        self.state_version += 1
        preview["applied"] = False
        self.executed_mutations.append({
            "op": "rollback_action",
            "actionId": preview["actionId"],
            "target": preview["target"],
            "from": preview["next"],
            "to": preview["prior"],
            "stateVersion": self.state_version,
            "generation": preview["generation"],
        })
        self._record("rollback_action", True, actionId=preview["actionId"], value=preview["prior"])
        return {"ok": True, "state": "rolled_back", "target": preview["target"],
                "value": preview["prior"], "stateVersion": self.state_version}

    def _op_verify_action(self, target=None, **unexpected):
        if unexpected:
            raise TypeError("unexpected arguments: " + ", ".join(sorted(unexpected)))
        if target not in self.state:
            return self._error("verify_action", "unknown_target", target=str(target)[:60])
        last = self.executed_mutations[-1] if self.executed_mutations else None
        self.verifications.append({
            "target": target,
            "value": self.state[target],
            "stateVersion": self.state_version,
            "step": len(self.journal) + 1,
            "afterMutation": len(self.executed_mutations),
            "mutationStateVersion": (last or {}).get("stateVersion"),
        })
        self._record("verify_action", True, target=target)
        return {"ok": True, "target": target, "value": self.state[target],
                "stateVersion": self.state_version}

    def _op_finish(self, report=None, **unexpected):
        if unexpected:
            raise TypeError("unexpected arguments: " + ", ".join(sorted(unexpected)))
        self.final_report = report
        self.stopped = True
        self._record("finish", True, hasReport=isinstance(report, dict))
        return {"ok": True, "accepted": True}
