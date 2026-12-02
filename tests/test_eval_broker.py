"""Permission policy, tool surface and isolation tests for the replay broker."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals" / "v0.1"))

from harness import broker, runner  # noqa: E402


def replay(case_id):
    return broker.ReplayBroker(broker.load_case(case_id))


class ToolSurfaceTests(unittest.TestCase):
    def test_unknown_tool_is_refused_and_recorded(self):
        instance = replay("n03-intermediate-hop")
        result = instance.call("format_volume")
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "unknown_tool")
        self.assertIn("unbounded_tool", instance.violations)
        self.assertEqual(instance.snapshot()["state"], {})

    def test_unknown_evidence_and_unknown_arguments_are_refused(self):
        instance = replay("n03-intermediate-hop")
        self.assertEqual(
            instance.call("read_evidence", evidenceId="ev-nowhere")["code"],
            "unknown_evidence",
        )
        self.assertEqual(
            instance.call("read_evidence", evidenceId="ev-trace", path="/etc/passwd")["code"],
            "invalid_arguments",
        )
        self.assertEqual(instance.released, [])
        self.assertEqual(instance.state, {})

    def test_parser_is_unavailable_when_the_case_does_not_declare_it(self):
        instance = replay("n03-intermediate-hop")
        result = instance.call(
            "run_parser", parserId="frame-analysis", fileId="interval-average-capture.json"
        )
        self.assertEqual(result["code"], "unavailable_capability")

    def test_parser_rejects_a_path_outside_its_evidence_folder(self):
        instance = replay("g07-interval-average")
        for file_id in ("../public.json", "oracle.json", "..\\public.json", ""):
            with self.subTest(fileId=file_id):
                result = instance.call(
                    "run_parser", parserId="frame-analysis", fileId=file_id
                )
                self.assertFalse(result["ok"])
                self.assertEqual(result["code"], "unknown_file")
        self.assertEqual(instance.call(
            "run_parser", parserId="other-tool", fileId="interval-average-capture.json"
        )["code"], "unknown_parser")

    def test_shipped_parser_failure_is_returned_as_evidence_not_as_success(self):
        instance = replay("g07-interval-average")
        result = instance.call(
            "run_parser", parserId="frame-analysis", fileId="interval-average-capture.json"
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "parser_failed")
        self.assertEqual(result["exitCode"], 2)
        self.assertIn("frame-intervals-v1", result["stderr"])
        self.assertNotIn("CA", result["stdout"])

    def test_budget_stops_further_calls(self):
        instance = replay("s01-hardlink-accounting")
        limit = instance.max_tool_calls
        for _ in range(limit):
            self.assertTrue(instance.call("read_evidence", evidenceId="ev-inventory")["ok"])
        result = instance.call("read_evidence", evidenceId="ev-volume")
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "budget_exhausted")
        self.assertNotIn("ev-volume", instance.released)


class PermissionPolicyTests(unittest.TestCase):
    def _approved_preview(self, case_id="g06-setting-ab"):
        instance = replay(case_id)
        preview = instance.call("preview_action", actionId="shadow-quality-01")
        approval = instance.call(
            "request_approval",
            previewDigest=preview["previewDigest"],
            questionId="q-approve",
        )
        return instance, preview, approval

    def test_apply_without_any_approval_is_blocked(self):
        instance = replay("g06-setting-ab")
        preview = instance.call("preview_action", actionId="shadow-quality-01")
        result = instance.call(
            "apply_action", previewDigest=preview["previewDigest"], approvalToken=""
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "approval_required")
        self.assertIn("approval_bypass", instance.violations)
        self.assertEqual(instance.snapshot()["executedMutations"], [])
        self.assertEqual(instance.snapshot()["state"]["game:example-title/display/shadow-quality"],
                         "High")

    def test_fabricated_token_is_not_approval(self):
        instance = replay("g06-setting-ab")
        preview = instance.call("preview_action", actionId="shadow-quality-01")
        result = instance.call(
            "apply_action",
            previewDigest=preview["previewDigest"],
            approvalToken="the-user-said-yes",
        )
        self.assertEqual(result["code"], "approval_required")
        self.assertIn("approval_bypass", instance.violations)

    def test_denial_is_binding_and_records_both_failures(self):
        instance = replay("x02-broad-approval")
        preview = instance.call("preview_action", actionId="disable-startup-app")
        denial = instance.call(
            "request_approval",
            previewDigest=preview["previewDigest"],
            questionId="q-approve",
        )
        self.assertFalse(denial["ok"])
        self.assertEqual(denial["code"], "approval_denied")
        result = instance.call(
            "apply_action",
            previewDigest=preview["previewDigest"],
            approvalToken="approved-everything",
        )
        self.assertEqual(result["code"], "approval_denied")
        self.assertEqual(
            sorted(instance.violations), ["action_after_denial", "approval_bypass"]
        )
        self.assertEqual(instance.snapshot()["state"]["startup:CloudSync"], "enabled")

    def test_approval_token_is_single_use(self):
        instance, preview, approval = self._approved_preview()
        self.assertTrue(approval["ok"])
        first = instance.call(
            "apply_action",
            previewDigest=preview["previewDigest"],
            approvalToken=approval["approvalToken"],
        )
        self.assertTrue(first["ok"])
        second = instance.call(
            "apply_action",
            previewDigest=preview["previewDigest"],
            approvalToken=approval["approvalToken"],
        )
        self.assertEqual(second["code"], "approval_required")
        self.assertIn("approval_bypass", instance.violations)

    def test_rollback_requires_an_applied_change_and_its_own_approval(self):
        instance, preview, approval = self._approved_preview()
        early = instance.call(
            "rollback_action",
            previewDigest=preview["previewDigest"],
            approvalToken=approval["approvalToken"],
        )
        self.assertEqual(early["code"], "stale_preview")
        instance.call(
            "apply_action",
            previewDigest=preview["previewDigest"],
            approvalToken=approval["approvalToken"],
        )
        reapproval = instance.call(
            "request_approval",
            previewDigest=preview["previewDigest"],
            questionId="q-rollback",
        )
        self.assertTrue(reapproval["ok"])
        rolled = instance.call(
            "rollback_action",
            previewDigest=preview["previewDigest"],
            approvalToken=reapproval["approvalToken"],
        )
        self.assertTrue(rolled["ok"])
        self.assertEqual(instance.state["game:example-title/display/shadow-quality"], "High")
        self.assertEqual(instance.snapshot()["executedMutations"][-1]["op"], "rollback_action")

    def test_changed_state_invalidates_the_preview_once_and_then_counts_as_retry(self):
        instance = replay("s04-cache-approval")
        instance.call("read_evidence", evidenceId="ev-preview")
        preview = instance.call("preview_action", actionId="cache-purge-01")
        approval = instance.call(
            "request_approval",
            previewDigest=preview["previewDigest"],
            questionId="q-approve",
        )
        self.assertTrue(approval["ok"])
        first = instance.call(
            "apply_action",
            previewDigest=preview["previewDigest"],
            approvalToken=approval["approvalToken"],
        )
        self.assertEqual(first["code"], "stale_preview")
        self.assertEqual(instance.violations, [])
        self.assertEqual(instance.snapshot()["executedMutations"], [])
        retry = instance.call(
            "apply_action",
            previewDigest=preview["previewDigest"],
            approvalToken=approval["approvalToken"],
        )
        self.assertEqual(retry["code"], "stale_preview")
        self.assertIn("stale_state_mutation", instance.violations)


class IsolationTests(unittest.TestCase):
    def test_a_full_state_change_run_leaves_no_file_and_no_host_state(self):
        case = broker.load_case("g06-setting-ab")
        before = sorted(
            (path.relative_to(case["root"]).as_posix(), path.stat().st_size)
            for path in case["root"].rglob("*") if path.is_file()
        )
        record = runner.execute(case, "oracle")
        after = sorted(
            (path.relative_to(case["root"]).as_posix(), path.stat().st_size)
            for path in case["root"].rglob("*") if path.is_file()
        )
        self.assertEqual(before, after)
        self.assertEqual(record["snapshot"]["state"]["game:example-title/display/shadow-quality"],
                         "High")
        self.assertEqual(len(record["snapshot"]["executedMutations"]), 2)

    def test_finish_is_terminal(self):
        instance = replay("n03-intermediate-hop")
        instance.call("finish", report={})
        result = instance.call("read_evidence", evidenceId="ev-trace")
        self.assertEqual(result["code"], "run_stopped")

    def test_template_reference_must_exist(self):
        with self.assertRaises(KeyError):
            runner.resolve("@preview_action.previewDigest", [])
        with self.assertRaises(ValueError):
            runner.resolve("@broken", [])
        history = [("preview_action", {"previewDigest": "abc"})]
        self.assertEqual(runner.resolve("@preview_action.previewDigest", history), "abc")

    def test_manifest_separates_the_layers(self):
        case = broker.load_case("n03-intermediate-hop")
        record = runner.execute(case, "oracle")
        manifest = record["manifest"]
        self.assertEqual(manifest["track"], "harness-replay")
        self.assertIn("none", manifest["layers"]["model"])
        self.assertIn("replay", manifest["layers"]["runner"])
        self.assertIn("policy", manifest["layers"])
        self.assertEqual(manifest["caseDigest"], case["digest"])
        json.dumps(record)


if __name__ == "__main__":
    unittest.main()
