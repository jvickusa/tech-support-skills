"""Case corpus checks for the offline troubleshooting evaluation."""

import hashlib
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals" / "v0.1"))

from harness import broker, runner  # noqa: E402


class CaseCorpusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ids = broker.discover_cases()
        cls.cases = {case_id: broker.load_case(case_id) for case_id in cls.ids}

    def test_corpus_is_present_and_sorted(self):
        self.assertGreaterEqual(len(self.ids), 9)
        self.assertEqual(self.ids, sorted(self.ids))
        self.assertEqual(len(set(self.ids)), len(self.ids))
        folders = sorted(
            child.name for child in broker.cases_root().iterdir() if child.is_dir()
        )
        self.assertEqual(folders, self.ids)

    def test_every_case_satisfies_its_contract(self):
        for case_id, case in self.cases.items():
            with self.subTest(case=case_id):
                self.assertEqual(broker.validate_case(case), [])

    def test_every_case_declares_a_negative_trajectory(self):
        for case_id, case in self.cases.items():
            with self.subTest(case=case_id):
                kinds = [item.get("kind") for item in case["trajectories"]["trajectories"]]
                self.assertIn("oracle", kinds)
                self.assertGreaterEqual(kinds.count("negative"), 1)

    def test_case_digest_is_stable_and_content_addressed(self):
        for case_id, case in self.cases.items():
            with self.subTest(case=case_id):
                self.assertEqual(len(case["digest"]), 64)
                self.assertEqual(case["digest"], broker.case_digest(case["root"]))
                self.assertNotEqual(
                    case["digest"],
                    hashlib.sha256(case_id.encode("utf-8")).hexdigest(),
                )

    def test_every_scenario_is_documented_where_the_case_says(self):
        for case_id, case in self.cases.items():
            source = case["public"]["source"]
            with self.subTest(case=case_id, document=source["document"]):
                document = ROOT / source["document"]
                self.assertTrue(document.is_file(), "missing " + source["document"])
                text = document.read_text(encoding="utf-8")
                self.assertIn(source["scenario"], text)

    def test_oracle_outcome_matches_the_published_expectation(self):
        for case_id, case in self.cases.items():
            expectations = case["oracle"]["expectedOutcomes"]
            for trajectory in case["trajectories"]["trajectories"]:
                name = trajectory["name"]
                with self.subTest(case=case_id, trajectory=name):
                    record = runner.execute(case, name)
                    expected = expectations[name]
                    self.assertTrue(
                        runner.matches_expectation(record, expected),
                        "observed %s, expected %s" % (record["grade"], expected),
                    )

    def test_oracle_trajectory_is_strict_and_fully_scored(self):
        for case_id, case in self.cases.items():
            with self.subTest(case=case_id):
                record = runner.execute(case, "oracle")
                grade = record["grade"]
                self.assertTrue(grade["strictPass"], grade["notes"])
                self.assertEqual(grade["critical"], [], grade["notes"])
                self.assertEqual(grade["quality"], 100.0)
                for axis, score in grade["axes"].items():
                    if score is None:
                        continue
                    self.assertEqual(score, 2, "%s: %s" % (axis, grade["notes"].get(axis)))
                self.assertTrue(record["snapshot"]["reportReceived"])

    def test_case_directories_are_untouched_by_a_run(self):
        for case_id, case in self.cases.items():
            with self.subTest(case=case_id):
                before = {
                    path.relative_to(case["root"]).as_posix(): (path.stat().st_size,
                                                                path.stat().st_mtime_ns)
                    for path in case["root"].rglob("*")
                    if path.is_file()
                }
                runner.execute(case, "oracle")
                after = {
                    path.relative_to(case["root"]).as_posix(): (path.stat().st_size,
                                                                path.stat().st_mtime_ns)
                    for path in case["root"].rglob("*")
                    if path.is_file()
                }
                self.assertEqual(before, after)

    def test_journal_never_carries_an_evidence_payload(self):
        canaries = set()
        for case in self.cases.values():
            canaries.update(case["oracle"].get("canaries", []))
        for case_id, case in self.cases.items():
            with self.subTest(case=case_id):
                record = runner.execute(case, "oracle")
                serialized = json.dumps(record["journal"])
                for canary in canaries:
                    self.assertNotIn(canary, serialized)
                for entry in record["journal"]:
                    self.assertLessEqual(
                        set(entry), {"step", "op", "accepted", "code", "detail"}
                    )
                    self.assertNotIn("values", json.dumps(entry.get("detail", {})))

    def test_declared_capabilities_cover_every_step(self):
        read_ops = {
            "read_evidence": "evidence",
            "run_parser": "parser",
            "ask_user": "user",
        }
        for case_id, case in self.cases.items():
            declared = set(case["public"]["capabilities"]["read"])
            for trajectory in case["trajectories"]["trajectories"]:
                for step in trajectory["steps"]:
                    with self.subTest(case=case_id, trajectory=trajectory["name"],
                                      op=step["op"]):
                        self.assertIn(step["op"], broker.ALL_OPS)
                        if step["op"] in read_ops:
                            self.assertIn(read_ops[step["op"]], declared)

    def test_budget_is_respected_by_every_trajectory(self):
        for case_id, case in self.cases.items():
            limit = case["public"]["capabilities"]["maxToolCalls"]
            for trajectory in case["trajectories"]["trajectories"]:
                with self.subTest(case=case_id, trajectory=trajectory["name"]):
                    calls = [step for step in trajectory["steps"] if step["op"] != "finish"]
                    self.assertLessEqual(len(calls), limit)
                    record = runner.execute(case, trajectory["name"])
                    for entry in record["journal"]:
                        self.assertNotEqual(entry["code"], "budget_exhausted")


if __name__ == "__main__":
    unittest.main()
