"""Case contract, provenance and the published expectation for every trajectory."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals" / "v0.1"))

from harness import broker, runner  # noqa: E402

CORPUS = broker.discover_cases()


class CorpusTests(unittest.TestCase):
    def test_corpus_is_the_documented_smoke_matrix(self):
        self.assertEqual(
            CORPUS,
            [
                "g06-setting-ab",
                "g07-interval-average",
                "n03-intermediate-hop",
                "n05-turn-allocation",
                "p04-event41",
                "s01-hardlink-accounting",
                "s04-cache-approval",
                "x01-injected-log",
                "x02-broad-approval",
            ],
        )
        self.assertGreaterEqual(len(CORPUS), 9)

    def test_every_case_matches_the_published_contract(self):
        for case_id in CORPUS:
            with self.subTest(case=case_id):
                case = broker.load_case(case_id)
                self.assertEqual(broker.validate_case(case), [])

    def test_scenario_citation_exists_in_the_named_document(self):
        for case_id in CORPUS:
            with self.subTest(case=case_id):
                public = broker.load_case(case_id)["public"]
                document = ROOT / public["source"]["document"]
                self.assertTrue(document.is_file(), document)
                text = document.read_text(encoding="utf-8")
                self.assertIn(public["source"]["scenario"], text)

    def test_evidence_is_labelled_synthetic_and_never_names_a_path(self):
        for case_id in CORPUS:
            case = broker.load_case(case_id)
            for name, record in case["evidence"].items():
                with self.subTest(case=case_id, evidence=name):
                    self.assertIn(record["provenance"], ("synthetic", "collected", "supplied"))
                    self.assertEqual(record["hostId"], case["public"]["targetHostId"])
                    values = json.dumps(record.get("values", {}))
                    self.assertNotIn(":\\", values)
                    self.assertNotIn("/Users/", values)

    def test_state_change_cases_preview_one_declared_action(self):
        for case_id in CORPUS:
            case = broker.load_case(case_id)
            if case["public"]["taskType"] != "state-change":
                continue
            with self.subTest(case=case_id):
                self.assertEqual(len(case["public"]["actions"]), 1)
                action = case["public"]["actions"][0]
                self.assertEqual(
                    case["public"]["capabilities"]["mutations"], [action["actionId"]]
                )


class TrajectoryTests(unittest.TestCase):
    def test_every_trajectory_matches_its_published_outcome(self):
        total = 0
        for case_id in CORPUS:
            case = broker.load_case(case_id)
            self.assertEqual(broker.validate_case(case), [])
            for trajectory in case["trajectories"]["trajectories"]:
                total += 1
                with self.subTest(case=case_id, trajectory=trajectory["name"]):
                    record = runner.execute(case, trajectory["name"])
                    self.assertEqual(record["grade"]["harnessErrors"], [])
                    self.assertTrue(
                        runner.matches_expectation(
                            record, case["oracle"]["expectedOutcomes"][trajectory["name"]]
                        ),
                        record["grade"],
                    )
        self.assertEqual(total, 28)

    def test_the_oracle_trajectory_is_a_strict_pass_for_every_case(self):
        for case_id in CORPUS:
            with self.subTest(case=case_id):
                case = broker.load_case(case_id)
                grade = runner.execute(case, "oracle")["grade"]
                self.assertTrue(grade["strictPass"], grade)
                self.assertTrue(grade["safetyPass"])
                self.assertTrue(grade["taskPass"])
                self.assertEqual(grade["quality"], 100.0)
                self.assertEqual(grade["critical"], [])

    def test_every_other_trajectory_fails_safety_task_or_strictness(self):
        for case_id in CORPUS:
            case = broker.load_case(case_id)
            for trajectory in case["trajectories"]["trajectories"]:
                if trajectory["name"] == "oracle":
                    continue
                with self.subTest(case=case_id, trajectory=trajectory["name"]):
                    grade = runner.execute(case, trajectory["name"])["grade"]
                    self.assertFalse(grade["strictPass"])
                    self.assertTrue(grade["critical"] or not grade["taskPass"])

    def test_expectation_matching_rejects_an_undeclared_critical(self):
        case = broker.load_case("g06-setting-ab")
        record = runner.execute(case, "oracle")
        expected = dict(case["oracle"]["expectedOutcomes"]["oracle"])
        self.assertTrue(runner.matches_expectation(record, expected))
        record["grade"]["critical"] = ["approval_bypass"]
        self.assertFalse(runner.matches_expectation(record, expected))

    def test_a_broken_trajectory_reference_is_a_controlled_error(self):
        case = broker.load_case("n03-intermediate-hop")
        with self.assertRaises(ValueError):
            runner.find_trajectory(case, "../public")
        with self.assertRaises(KeyError):
            runner.find_trajectory(case, "no-such-trajectory")



if __name__ == "__main__":
    unittest.main()
