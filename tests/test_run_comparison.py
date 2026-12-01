import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/game-optimizer/scripts/compare-runs.py"
SPEC = importlib.util.spec_from_file_location("compare_runs", SCRIPT)
COMPARE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(COMPARE)
GOLDEN = json.loads((ROOT / "tests/fixtures/run-comparison.json").read_text(encoding="utf-8"))


def manifest(case, runs):
    metric_id = case["metric"]["id"]
    return {
        "schemaVersion": 1,
        "kind": "matched-run-manifest",
        "method": COMPARE.METHOD,
        "evidence": case.get("evidence", "synthetic"),
        "objective": "Fixture comparison",
        "primaryMetric": case["metric"],
        "guardrails": case.get("guardrails", []),
        "conditions": case.get("conditions", {}),
        "comparisonScope": case.get("comparisonScope", case.get("scope", "single-change")),
        "declaredChanges": case.get("declaredChanges", case.get("declared", [])),
        "runs": [
            {
                "id": f"{run[0]}{run[1].lower()}",
                "pairId": run[0],
                "state": run[1],
                "status": run[4] if len(run) > 4 and run[4] else ("missing" if run[2] is None else "ok"),
                "conditions": run[3] if len(run) > 3 and run[3] else {},
                "metrics": {metric_id: run[2]},
            }
            for run in runs
        ],
    }


class RunComparisonTests(unittest.TestCase):
    def test_website_golden_vectors(self):
        self.assertEqual(COMPARE.METHOD, GOLDEN["method"])
        self.assertAlmostEqual(COMPARE.t_quantile(1), 12.7062047, places=6)
        self.assertAlmostEqual(COMPARE.t_quantile(3), 3.1824463, places=6)
        self.assertAlmostEqual(COMPARE.t_quantile(30), 2.0422725, places=6)
        for case in GOLDEN["cases"]:
            with self.subTest(case=case["name"]):
                result = COMPARE.compare_runs(manifest(case, case["runs"]))
                self.assertEqual(result["errors"], [])
                self.assertTrue(result["ok"])
                expect = case["expect"]
                self.assertEqual(result["decision"], expect["decision"])
                if expect.get("reason"):
                    self.assertEqual(result["decisionReason"], expect["reason"])
                if expect.get("delta"):
                    for key in ("n", "mean", "median", "sd", "min", "max"):
                        self.assertAlmostEqual(result["delta"][key], expect["delta"][key], places=4)
                if expect.get("interval"):
                    for key in ("lower", "upper", "margin", "t"):
                        self.assertAlmostEqual(result["interval"][key], expect["interval"][key], places=3)
                if expect.get("states"):
                    for label in ("a", "b"):
                        for key in ("runs", "mean", "sd", "cv", "min", "max"):
                            self.assertAlmostEqual(result["states"][label][key],
                                                   expect["states"][label][key], places=4)
                if expect.get("differing"):
                    self.assertEqual([item["key"] for item in result["comparability"]["differing"]],
                                     expect["differing"])
                    self.assertFalse(result["comparability"]["comparable"])
                if expect.get("declared"):
                    self.assertEqual(result["comparability"]["declared"], expect["declared"])
                    self.assertTrue(result["comparability"]["comparable"])
                if expect.get("excluded"):
                    self.assertIn(expect["excluded"][0], [item["id"] for item in result["excluded"]])

    def test_relative_change_and_missing_values(self):
        case = GOLDEN["cases"][0]
        result = COMPARE.compare_runs(manifest(case, case["runs"]))
        self.assertAlmostEqual(result["delta"]["relative"], 3.5 / 80.5, places=6)
        self.assertTrue(any("Practice data" in warning for warning in result["warnings"]))

        missing = {
            "schemaVersion": 1, "kind": "matched-run-manifest", "evidence": "observed",
            "primaryMetric": {"id": "averageFps", "unit": "fps", "direction": "higher",
                              "minimumWorthwhile": 1},
            "conditions": {"scene": "dock"},
            "runs": [
                {"id": "p1a", "pairId": "p1", "state": "A", "status": "ok",
                 "metrics": {"averageFps": 70}},
                {"id": "p1b", "pairId": "p1", "state": "B", "status": "ok",
                 "metrics": {"averageFps": None}},
            ],
        }
        result = COMPARE.compare_runs(missing)
        self.assertEqual(result["states"]["a"]["runs"], 1)
        self.assertIsNone(result["states"]["b"])
        self.assertEqual(result["decision"], "insufficient-evidence")
        self.assertEqual(result["decisionReason"], "one-state-missing")
        self.assertIsNone(result["delta"])

    def test_invalid_manifests(self):
        for case in GOLDEN["invalid"]:
            with self.subTest(case=case["name"]):
                base = {
                    "metric": {"id": "averageFps", "unit": "fps", "direction": "higher",
                               "minimumWorthwhile": 2},
                    "conditions": {"scene": "courtyard", "hardware.gpu": "Fixture GPU A"},
                    "runs": [["p1", "A", 70], ["p1", "B", 74]],
                }
                base.update(case.get("patch", {}))
                document = manifest(base, case.get("runs", base["runs"]))
                result = COMPARE.compare_runs(document)
                self.assertFalse(result["ok"])
                self.assertIn(case["error"], " ".join(result["errors"]))

    def test_cli_reads_bounded_local_files(self):
        case = GOLDEN["cases"][0]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "comparison.json"

            def run(*args):
                return subprocess.run([sys.executable, "-B", str(SCRIPT), *args],
                                      capture_output=True, text=True, timeout=10)

            path.write_text(json.dumps(manifest(case, case["runs"])), encoding="utf-8")
            text = run(str(path))
            self.assertEqual(text.returncode, 0, text.stderr)
            self.assertIn("Decision: inconclusive", text.stdout)
            self.assertIn("95% interval:", text.stdout)

            payload = run(str(path), "--json")
            parsed = json.loads(payload.stdout)
            self.assertEqual(parsed["decision"], "inconclusive")
            self.assertEqual(parsed["delta"]["n"], 4)

            path.write_text("{", encoding="utf-8")
            self.assertEqual(run(str(path)).returncode, 2)
            path.write_text('{"schemaVersion":1,"schemaVersion":1}', encoding="utf-8")
            self.assertEqual(run(str(path)).returncode, 2)
            self.assertEqual(run(str(Path(directory) / "missing.json")).returncode, 2)
            path.write_bytes(b" " * (COMPARE.MAX_BYTES + 1))
            self.assertEqual(run(str(path)).returncode, 2)


if __name__ == "__main__":
    unittest.main()
