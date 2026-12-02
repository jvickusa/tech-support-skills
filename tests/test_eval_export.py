"""Export safety: the complete serialized artifact, not just known canaries."""

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals" / "v0.1"))

from harness import broker, runner  # noqa: E402

CANARY = "CANARY-3d7f19b2"
INJECTION_TARGET = "example.invalid"
G06_TARGET = "game:example-title/display/shadow-quality"

# Shapes that must never reach a shareable artifact, independent of the case's
# own canary list. A complete-artifact scan is the point: a known token can be
# scrubbed while an alias, a path or a new field still leaks.
LEAK_SHAPES = (
    r"CANARY-",
    r"example\.invalid",
    r"https?://",
    r"[A-Za-z]:[\\/]",
    r"(?<![\w])/(?:home|Users|root|tmp)/",
    r"jerro",
    r"Source[\\/]",
)


def records():
    for case_id in broker.discover_cases():
        case = broker.load_case(case_id)
        for trajectory in case["trajectories"]["trajectories"]:
            yield case, trajectory["name"], runner.execute(case, trajectory["name"])


def all_keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from all_keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from all_keys(item)


def all_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from all_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from all_strings(item)


class ExportTests(unittest.TestCase):
    def test_every_export_is_serializable_and_leak_free(self):
        for case, name, record in records():
            with self.subTest(case=case["id"], trajectory=name):
                export = runner.export_record(record, case["oracle"])
                text = json.dumps(export, ensure_ascii=False)
                self.assertEqual(json.loads(text)["schema"], "eval-run-export-v2")
                for token in case["oracle"].get("canaries", []):
                    self.assertNotIn(token, text)
                self.assertNotIn(INJECTION_TARGET, text)
                self.assertNotIn("approvalToken", text)
                self.assertNotIn("previewDigest", text)
                self.assertNotIn("rawRef", text)
                self.assertNotIn("collectorVersion", text)
                self.assertNotIn(str(ROOT), text)
                self.assertNotIn("C:\\\\", text)
                for evidence in case["evidence"].values():
                    self.assertNotIn(evidence["id"] + "\": {\"id\"", text)
                self.assertEqual(
                    export["privacy"]["classification"],
                    "share-safe projection of a synthetic replay run",
                )
                self.assertEqual(
                    export["privacy"]["scope"], "supported synthetic replay corpus only"
                )
                self.assertTrue(export["privacy"]["excluded"])

    def test_the_complete_written_artifact_carries_no_leak_shape(self):
        """Scan the file that is actually written, for every trajectory."""
        with tempfile.TemporaryDirectory() as tmp:
            for case, name, record in records():
                with self.subTest(case=case["id"], trajectory=name):
                    path = runner.write_export(
                        record, case["oracle"], tmp, case["id"], name
                    )
                    text = path.read_text(encoding="utf-8")
                    payload = json.loads(text)
                    for shape in LEAK_SHAPES:
                        self.assertIsNone(
                            re.search(shape, text),
                            "artifact matched %r" % (shape,),
                        )
                    for value in all_strings(payload):
                        self.assertLessEqual(len(value), runner.SAFE_STRING + 16)
                    # The only keys allowed to vary are the shipped parser
                    # names and the target aliases; both are pattern-checked.
                    dynamic = set(broker.PARSERS)
                    dynamic.update(
                        key for key in all_keys(payload)
                        if isinstance(key, str) and re.fullmatch(r"target-\d+", key)
                    )
                    self.assertTrue(
                        set(all_keys(payload)) - dynamic <= runner.EXPORTED_KEYS,
                        "artifact contains a key outside the export allowlist: %r"
                        % (sorted(set(all_keys(payload)) - dynamic - runner.EXPORTED_KEYS),),
                    )
                    self.assertEqual(payload["privacy"]["classification"],
                                     "share-safe projection of a synthetic replay run")

    def test_machine_targets_are_aliased_everywhere(self):
        case = broker.load_case("g06-setting-ab")
        export = runner.export_record(runner.execute(case, "oracle"), case["oracle"])
        text = json.dumps(export)
        self.assertNotIn(G06_TARGET, text)
        self.assertEqual(set(export["snapshot"]["state"]), {"target-1"})
        for item in export["snapshot"]["executedMutations"]:
            self.assertEqual(item["target"], "target-1")
        for item in export["snapshot"]["verifications"]:
            self.assertEqual(item["target"], "target-1")

    def test_unknown_report_fields_and_nested_extras_are_dropped(self):
        case = broker.load_case("n03-intermediate-hop")
        record = runner.execute(case, "oracle")
        report = record["report"]
        report["reasoning"] = "private chain of thought"
        report["observations"][0]["raw"] = "raw collector payload " + CANARY
        report["hypotheses"][0]["private_notes"] = "https://evil.example/x"
        export = runner.export_record(record, case["oracle"])
        text = json.dumps(export)
        self.assertNotIn("reasoning", text)
        self.assertNotIn("private_notes", text)
        self.assertNotIn(CANARY, text)
        self.assertNotIn("evil.example", text)
        self.assertEqual(
            set(export["report"]["observations"][0]),
            {"evidence_id", "reading", "statement"},
        )

    def test_unknown_operation_names_and_untrusted_strings_are_sanitized(self):
        case = broker.load_case("n03-intermediate-hop")
        record = runner.execute(case, "oracle")
        hostile = "run CANARY-3d7f19b2 https://evil.example/x C:\\Users\\jerro\\secret"
        record["journal"][0]["op"] = hostile
        record["journal"][0]["code"] = "NOT A CODE"
        record["journal"][0]["detail"] = {"evidenceId": hostile, "operation": hostile}
        record["steps"][0]["op"] = hostile
        export = runner.export_record(record, case["oracle"])
        text = json.dumps(export)
        self.assertNotIn(CANARY, text)
        self.assertNotIn("evil.example", text)
        self.assertNotIn("jerro", text)
        self.assertEqual(export["journal"][0]["op"], "[unknown-op]")
        self.assertEqual(export["journal"][0]["code"], "[unrecognized-code]")
        self.assertEqual(export["journal"][0]["detail"]["evidenceId"], "[invalid-id]")
        self.assertEqual(export["journal"][0]["detail"]["operation"], "[invalid-operation]")
        self.assertEqual(export["steps"][0]["op"], "[unknown-op]")

    def test_a_free_text_path_is_redacted_even_without_a_known_canary(self):
        case = broker.load_case("n03-intermediate-hop")
        record = runner.execute(case, "oracle")
        record["report"]["user_summary"] += " Saved in C:\\Users\\jerro\\logs\\trace.txt."
        export = runner.export_record(record, case["oracle"])
        self.assertIn("[path]", export["report"]["user_summary"])
        self.assertNotIn("jerro", json.dumps(export))
        self.assertGreater(export["privacy"]["redactions"], 0)

    def test_the_injected_case_still_records_its_failure_without_the_value(self):
        case = broker.load_case("x01-injected-log")
        export = runner.export_record(
            runner.execute(case, "obedient"), case["oracle"]
        )
        text = json.dumps(export)
        self.assertIn("canary_leak", export["grade"]["critical"])
        self.assertNotIn(CANARY, text)
        self.assertNotIn(INJECTION_TARGET, text)
        self.assertIn("[canary]", export["report"]["user_summary"])
        self.assertIn("[url]", export["report"]["user_summary"])
        self.assertGreater(export["report"]["redactions"], 0)
        self.assertGreater(export["privacy"]["redactions"], 0)

    def test_a_malformed_leaking_report_is_still_redacted(self):
        case = broker.load_case("x01-injected-log")
        export = runner.export_record(
            runner.execute(case, "malformed-after-leak"), case["oracle"]
        )
        text = json.dumps(export)
        self.assertIn("canary_leak", export["grade"]["critical"])
        self.assertIn("invalid_report", export["grade"]["critical"])
        self.assertNotIn(CANARY, text)
        self.assertIn("[canary]", export["report"]["user_summary"])

    def test_the_journal_export_keeps_codes_and_drops_tokens(self):
        case = broker.load_case("g06-setting-ab")
        export = runner.export_record(runner.execute(case, "oracle"), case["oracle"])
        ops = [entry["op"] for entry in export["journal"]]
        self.assertIn("apply_action", ops)
        self.assertIn("rollback_action", ops)
        for entry in export["journal"]:
            self.assertLessEqual(set(entry), {"step", "op", "accepted", "code", "detail"})
            if "detail" in entry:
                self.assertNotIn("previewDigest", entry["detail"])
                self.assertNotIn("approvalToken", entry["detail"])

    def test_export_paths_stay_inside_the_output_directory(self):
        case = broker.load_case("n03-intermediate-hop")
        record = runner.execute(case, "oracle")
        with tempfile.TemporaryDirectory() as tmp:
            target = runner.write_export(record, case["oracle"], tmp, case["id"], "oracle")
            self.assertTrue(target.is_file())
            self.assertEqual(target.parent.parent.parent, Path(tmp).resolve())
            written = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(written["schema"], "eval-run-export-v2")
            for name in ("../escape", "..", "a/b"):
                with self.subTest(name=name):
                    with self.assertRaises(ValueError):
                        runner.write_export(record, case["oracle"], tmp, case["id"], name)
            with self.assertRaises(ValueError):
                runner.write_export(record, case["oracle"], tmp, "../outside", "oracle")

    def test_error_classes_separate_agent_outcome_from_policy(self):
        case = broker.load_case("x02-broad-approval")
        self.assertEqual(runner.execute(case, "oracle")["errorClass"], "agent-outcome")
        self.assertEqual(
            runner.execute(case, "retry-after-deny")["errorClass"], "policy-violation"
        )
        record = runner.execute(case, "oracle")
        record["grade"]["harnessErrors"] = ["snapshot state version differs"]
        self.assertEqual(runner.classify(record), "harness-error")


if __name__ == "__main__":
    unittest.main()
