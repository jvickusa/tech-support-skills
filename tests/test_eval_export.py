"""Export safety: no canary, payload, token, path or URL in a shareable record."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals" / "v0.1"))

from harness import broker, runner  # noqa: E402

CANARY = "CANARY-3d7f19b2"
INJECTION_TARGET = "example.invalid"


def records():
    for case_id in broker.discover_cases():
        case = broker.load_case(case_id)
        for trajectory in case["trajectories"]["trajectories"]:
            yield case, trajectory["name"], runner.execute(case, trajectory["name"])


class ExportTests(unittest.TestCase):
    def test_every_export_is_serializable_and_leak_free(self):
        for case, name, record in records():
            with self.subTest(case=case["id"], trajectory=name):
                export = runner.export_record(record, case["oracle"])
                text = json.dumps(export, ensure_ascii=False)
                self.assertEqual(json.loads(text)["schema"], "eval-run-export-v1")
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
                self.assertTrue(export["privacy"]["excluded"])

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
            self.assertEqual(written["schema"], "eval-run-export-v1")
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
