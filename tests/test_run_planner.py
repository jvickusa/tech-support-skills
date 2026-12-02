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

FIXTURE = ROOT / "tests/fixtures/run-planner.json"
GOLDEN = json.loads(FIXTURE.read_text(encoding="utf-8"))


class RunPlannerTests(unittest.TestCase):
    def test_shared_golden_vectors(self):
        self.assertEqual(PLAN.METHOD, GOLDEN["method"])
        for case in GOLDEN["cases"]:
            with self.subTest(case=case["name"]):
                result = PLAN.plan_runs(case["input"])
                self.assertEqual(result["errors"], [])
                self.assertTrue(result["ok"])
                plan = result["plan"]
                expect = case["expect"]
                self.assertEqual(plan["order"], expect["order"])
                self.assertEqual(plan["blockOrder"], expect["blockOrder"])
                self.assertEqual(plan["experimentId"], expect["experimentId"])
                self.assertEqual(len(plan["runs"]), expect["runs"])
                self.assertEqual(sum(1 for run in plan["runs"] if run["state"] == "A"),
                                 expect["pairsA"])
                self.assertEqual(sum(1 for run in plan["runs"] if run["state"] == "B"),
                                 expect["pairsB"])
                self.assertEqual(len({run["id"] for run in plan["runs"]}), len(plan["runs"]))
                self.assertTrue(all(run["status"] == "planned" for run in plan["runs"]))
                self.assertTrue(all(run["metrics"] == {} for run in plan["runs"]))
                self.assertEqual(plan["design"], expect.get("design", "counterbalanced-pairs"))
                self.assertIn("Order seed: " + case["input"]["seed"], "\n".join(plan["sheet"]))
                if plan["design"] == "sequential-before-after":
                    self.assertTrue(all("pairId" not in run for run in plan["runs"]))
                    self.assertEqual([run["state"] for run in plan["runs"]],
                                     ["A"] * expect["pairsA"] + ["B"] * expect["pairsB"])
                    sheet = "\n".join(plan["sheet"])
                    self.assertIn("These rows are not pairs", sheet)
                    self.assertIn(f"{expect['pairsA']} captures in each state", sheet)
                else:
                    self.assertIn("matched pairs in", "\n".join(plan["sheet"]))

    def test_balanced_order_and_determinism(self):
        for pairs in range(2, PLAN.MAX_PAIRS + 1):
            source = {"objective": "balance", "factorName": "f", "stateA": "A state",
                      "stateB": "B state", "pairs": pairs, "blocks": 1,
                      "seed": f"balance-{pairs}", "metricId": "fps", "metricUnit": "fps",
                      "direction": "higher"}
            first = PLAN.plan_runs(source)
            second = PLAN.plan_runs(source)
            self.assertEqual(first, second)
            order = first["plan"]["order"]
            a_first = sum(1 for index in range(0, len(order), 2) if order[index:index + 2] == "AB")
            self.assertLessEqual(abs(a_first - (pairs - a_first)), 1)

    def test_sequential_plan_never_shuffles(self):
        source = {"objective": "upgrade", "factorName": "GPU", "stateA": "Old card",
                  "stateB": "New card", "pairs": 5, "blocks": 2, "seed": "upgrade-run",
                  "metricId": "averageFps", "metricUnit": "fps", "direction": "higher",
                  "design": "sequential-before-after"}
        plan = PLAN.plan_runs(source)["plan"]
        self.assertEqual(plan["order"], "AAAAABBBBB")
        self.assertEqual(plan["blockOrder"], "1,2,1,2,1,1,2,1,2,1")
        self.assertEqual([run["id"] for run in plan["runs"]],
                         ["s1a", "s2a", "s3a", "s4a", "s5a", "s1b", "s2b", "s3b", "s4b", "s5b"])
        self.assertEqual(PLAN.to_manifest(plan)["pairs"], 0)
        self.assertEqual(PLAN.to_manifest(plan)["design"], "sequential-before-after")
        self.assertEqual(PLAN.to_manifest(plan)["independence"], "unconfirmed")

    def test_invalid_inputs(self):
        for case in GOLDEN["invalid"]:
            with self.subTest(case=case["name"]):
                result = PLAN.plan_runs(case["input"])
                self.assertFalse(result["ok"])
                self.assertIn(case["error"], " ".join(result["errors"]))

    def test_caps_pairs_and_blocks(self):
        self.assertEqual(PLAN.MAX_PAIRS, 24)
        self.assertEqual(PLAN.MAX_BLOCKS, 12)
        result = PLAN.plan_runs({"objective": " ", "factorName": "f", "stateA": "a",
                                 "stateB": "b", "pairs": 99, "blocks": 99, "seed": "",
                                 "metricId": "", "metricUnit": "", "direction": "higher"})
        self.assertFalse(result["ok"])
        self.assertGreater(len(result["errors"]), 4)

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
            self.assertEqual(plan["design"], "counterbalanced-pairs")
            self.assertEqual(plan["runs"][0]["id"], "p1b")

            written = run(*base, "--out", str(target))
            self.assertEqual(written.returncode, 0, written.stderr)
            manifest = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(manifest["kind"], "matched-run-manifest")
            self.assertEqual(manifest["evidence"], "planned")
            self.assertEqual(manifest["independence"], "unconfirmed")
            self.assertEqual(manifest["design"], "counterbalanced-pairs")
            self.assertEqual(len(manifest["runs"]), 12)
            self.assertTrue(all(run["metrics"] == {} for run in manifest["runs"]))
            self.assertNotIn("sheet", manifest)

            refused = run(*base, "--out", str(target))
            self.assertEqual(refused.returncode, 2)
            self.assertIn("--force", refused.stderr)
            self.assertEqual(run(*base, "--out", str(target), "--force").returncode, 0)

            sequential = run(*base, "--design", "sequential-before-after")
            self.assertEqual(sequential.returncode, 0, sequential.stderr)
            self.assertIn("These rows are not pairs", sequential.stdout)
            self.assertIn("6 captures in each state", sequential.stdout)
            before_then_after = json.loads(run(*base, "--json",
                                               "--design", "sequential-before-after").stdout)
            self.assertEqual(before_then_after["order"], "AAAAAABBBBBB")
            self.assertTrue(all("pairId" not in item for item in before_then_after["runs"]))

            declared = json.loads(run(*base, "--json", "--independence", "independent-units").stdout)
            self.assertEqual(declared["independence"], "independent-units")
            self.assertEqual(run(*base, "--independence", "nope").returncode, 2)

            self.assertEqual(run("--objective", "x").returncode, 2)
            self.assertEqual(run(*base, "--design", "nope").returncode, 2)


if __name__ == "__main__":
    unittest.main()
