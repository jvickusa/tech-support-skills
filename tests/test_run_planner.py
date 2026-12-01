import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/game-optimizer/scripts/plan-runs.py"
SPEC = importlib.util.spec_from_file_location("plan_runs", SCRIPT)
PLAN = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PLAN)
GOLDEN = json.loads((ROOT / "tests/fixtures/run-planner.json").read_text(encoding="utf-8"))


class RunPlannerTests(unittest.TestCase):
    def test_website_golden_vectors(self):
        self.assertEqual(PLAN.METHOD, GOLDEN["method"])
        for case in GOLDEN["cases"]:
            with self.subTest(case=case["name"]):
                result = PLAN.plan_runs(case["input"])
                self.assertEqual(result["errors"], [])
                self.assertTrue(result["ok"])
                plan = result["plan"]
                self.assertEqual(plan["order"], case["expect"]["order"])
                self.assertEqual(plan["blockOrder"], case["expect"]["blockOrder"])
                self.assertEqual(plan["experimentId"], case["expect"]["experimentId"])
                self.assertEqual(len(plan["runs"]), case["expect"]["runs"])
                self.assertEqual(sum(1 for run in plan["runs"] if run["state"] == "A"),
                                 case["expect"]["pairsA"])
                self.assertEqual(sum(1 for run in plan["runs"] if run["state"] == "B"),
                                 case["expect"]["pairsB"])
                self.assertEqual(len({run["id"] for run in plan["runs"]}), len(plan["runs"]))
                self.assertTrue(all(run["status"] == "planned" for run in plan["runs"]))
                self.assertIn("Order seed: " + case["input"]["seed"], "\n".join(plan["sheet"]))

    def test_balanced_order_and_determinism(self):
        for pairs in range(2, PLAN.MAX_PAIRS + 1):
            source = {"objective": "balance", "factorName": "f", "stateA": "A state",
                      "stateB": "B state", "pairs": pairs, "blocks": 1,
                      "seed": f"balance-{pairs}", "metricId": "fps", "metricUnit": "fps",
                      "direction": "higher"}
            first = PLAN.plan_runs(source)
            second = PLAN.plan_runs(source)
            self.assertEqual(first, second)
            a_first = sum(1 for index in range(0, len(first["plan"]["order"]), 2)
                          if first["plan"]["order"][index:index + 2] == "AB")
            self.assertLessEqual(abs(a_first - (pairs - a_first)), 1)

    def test_invalid_inputs(self):
        for case in GOLDEN["invalid"]:
            with self.subTest(case=case["name"]):
                result = PLAN.plan_runs(case["input"])
                self.assertFalse(result["ok"])
                self.assertIn(case["error"], " ".join(result["errors"]))

    def test_cli_sheet_json_and_fillable_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "plan.json"

            def run(*args):
                return subprocess.run([sys.executable, "-B", str(SCRIPT), *args],
                                      capture_output=True, text=True, timeout=10)

            base = ["--objective", "Smoother courtyard", "--factor", "Game Mode",
                    "--a", "Game Mode off", "--b", "Game Mode on", "--pairs", "6",
                    "--blocks", "2", "--seed", "doorway-2026-12", "--metric", "averageFps",
                    "--unit", "fps", "--direction", "higher", "--margin", "3",
                    "--guardrail", "Image quality accepted"]
            sheet = run(*base)
            self.assertEqual(sheet.returncode, 0, sheet.stderr)
            self.assertIn("Matched trial sheet (matched-runs-v1)", sheet.stdout)
            self.assertIn("6 matched pairs in 2 block(s)", sheet.stdout)
            self.assertEqual(sheet.stdout.count("· value A ____"), 6)

            payload = run(*base, "--json")
            plan = json.loads(payload.stdout)
            self.assertEqual(plan["order"], "BAABBAABBAAB")
            self.assertEqual(plan["runs"][0]["id"], "p1b")

            written = run(*base, "--out", str(target))
            self.assertEqual(written.returncode, 0, written.stderr)
            manifest = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(manifest["kind"], "matched-run-manifest")
            self.assertEqual(manifest["evidence"], "planned")
            self.assertEqual(len(manifest["runs"]), 12)
            self.assertTrue(all(run["metrics"] == {} for run in manifest["runs"]))
            self.assertNotIn("sheet", manifest)

            refused = run(*base, "--out", str(target))
            self.assertEqual(refused.returncode, 2)
            self.assertIn("--force", refused.stderr)
            self.assertEqual(run(*base, "--out", str(target), "--force").returncode, 0)

            self.assertEqual(run("--objective", "x").returncode, 2)


if __name__ == "__main__":
    unittest.main()
