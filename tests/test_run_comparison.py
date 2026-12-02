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

FIXTURE = ROOT / "tests/fixtures/run-comparison.json"
GOLDEN = json.loads(FIXTURE.read_text(encoding="utf-8"))
BASE = GOLDEN["base"]
CASES = GOLDEN["cases"]


def build(case):
    """The same merge the TypeScript suite performs on the shared fixture."""
    document = dict(BASE)
    document.update(case.get("manifest") or {})
    run_conditions = case.get("runConditions") or {}
    overrides = case.get("runConditionOverrides") or {}
    runs = []
    for run in case["runs"]:
        extra = {}
        extra.update(run_conditions.get(run["state"], {}))
        extra.update(overrides.get(run["id"], {}))
        runs.append({**run, **({"conditions": extra} if extra else {})})
    document["runs"] = runs
    return document


def case_named(name):
    for case in CASES:
        if case["name"] == name:
            return case
    raise AssertionError(f"fixture case {name!r} is missing")


class RunComparisonTests(unittest.TestCase):
    def check_numbers(self, actual, expected, where):
        self.assertIsNotNone(actual, where)
        for key, value in expected.items():
            label = f"{where}.{key}"
            if key in ("n", "df", "runs"):
                self.assertEqual(actual[key], value, label)
            elif key == "t":
                self.assertAlmostEqual(actual[key], value, places=4, msg=label)
            elif value is None:
                self.assertIsNone(actual.get(key), label)
            else:
                self.assertAlmostEqual(actual[key], value, places=3, msg=label)

    def test_pins_the_method_and_the_quantiles(self):
        self.assertEqual(COMPARE.METHOD, GOLDEN["method"])
        self.assertAlmostEqual(COMPARE.t_quantile(1), 12.7062047, places=6)
        self.assertAlmostEqual(COMPARE.t_quantile(3), 3.1824463, places=6)
        self.assertAlmostEqual(COMPARE.t_quantile(30), 2.0422725, places=6)
        self.assertAlmostEqual(COMPARE.t_quantile(31), 1.959964, places=5)

    def test_shared_golden_vectors(self):
        for case in CASES:
            with self.subTest(case=case["name"]):
                result = COMPARE.compare_runs(build(case))
                wants = case["expect"]
                self.assertEqual(result["ok"], wants["ok"], " ".join(result["errors"]))
                if not wants["ok"]:
                    self.assertIn(wants["error"], " ".join(result["errors"]))
                    continue
                self.assertEqual(result["decision"], wants["decision"])
                if wants.get("reason"):
                    self.assertEqual(result["decisionReason"], wants["reason"])
                if wants.get("basis"):
                    self.assertEqual(result["decisionBasis"], wants["basis"])
                if wants.get("delta"):
                    self.check_numbers(result["delta"], wants["delta"], "delta")
                if "interval" in wants:
                    if wants["interval"] is None:
                        self.assertIsNone(result["interval"])
                    else:
                        self.check_numbers(result["interval"], wants["interval"], "interval")
                if wants.get("zeroSpread"):
                    self.assertTrue(result["interval"]["zeroSpread"])
                if wants.get("narrowerThanStep"):
                    self.assertTrue(result["interval"]["narrowerThanStep"])
                if wants.get("states"):
                    for state in ("a", "b"):
                        summary = result["states"][state]
                        self.assertIsNotNone(summary, state)
                        for key, value in wants["states"][state].items():
                            label = f"{state}.{key}"
                            if key == "runs":
                                self.assertEqual(summary[key], value, label)
                            elif value is None:
                                self.assertIsNone(summary.get(key), label)
                            else:
                                self.assertAlmostEqual(summary[key], value, places=3, msg=label)
                comparability = result["comparability"]
                if wants.get("differing"):
                    self.assertEqual([item["key"] for item in comparability["differing"]],
                                     wants["differing"])
                    self.assertFalse(comparability["comparable"])
                if wants.get("missingRequired"):
                    self.assertEqual(comparability["missingRequired"], wants["missingRequired"])
                if wants.get("unstable"):
                    self.assertEqual([item["key"] for item in comparability["unstable"]],
                                     wants["unstable"])
                if wants.get("matching"):
                    self.assertEqual(comparability["matching"], wants["matching"])
                    self.assertTrue(comparability["comparable"])
                if wants.get("declared"):
                    self.assertEqual(comparability["declared"], wants["declared"])
                if wants.get("failedGuardrails"):
                    self.assertEqual(result["guardrails"]["failed"], wants["failedGuardrails"])
                if wants.get("unknownGuardrails"):
                    self.assertEqual(result["guardrails"]["unknown"], wants["unknownGuardrails"])
                if wants.get("excluded"):
                    listed = [item["id"] for item in result["excluded"]]
                    for run_id in wants["excluded"]:
                        self.assertIn(run_id, listed)
                if wants.get("excludedNotes"):
                    notes = {item["id"]: item.get("note", "") for item in result["excluded"]}
                    for run_id, note in wants["excludedNotes"].items():
                        self.assertEqual(notes.get(run_id), note, run_id)
                if wants.get("unknown"):
                    self.assertEqual(comparability["unknown"], wants["unknown"])
                if wants.get("counts"):
                    self.assertEqual(result["counts"], wants["counts"])
                if wants.get("blocks"):
                    expected = wants["blocks"]
                    self.assertEqual([block["blockId"] for block in result["blocks"]],
                                     [block["blockId"] for block in expected])
                    for index, block in enumerate(expected):
                        self.assertEqual(result["blocks"][index]["pairs"], block["pairs"])
                        self.assertAlmostEqual(result["blocks"][index]["meanEffect"],
                                               block["meanEffect"], places=3)
                if wants.get("independence"):
                    self.assertEqual(result["independence"]["inference"], wants["independence"])
                if "pairs" in wants:
                    self.assertEqual(len(result["pairs"]), wants["pairs"])
                rendered = " ".join(result["warnings"])
                for warning in wants.get("warnings") or []:
                    self.assertIn(warning, rendered)

    def test_planned_documents_never_decide(self):
        case = case_named("four pairs with a positive mean and an interval that spans the margin")
        document = build(case)
        document["evidence"] = "planned"
        result = COMPARE.compare_runs(document)
        self.assertEqual(result["decision"], "insufficient-evidence")
        self.assertEqual(result["decisionReason"], "not-recorded")
        self.assertIsNotNone(result["interval"])

        finished = case_named("a whole interval inside the chosen margin is equivalent")
        document = build(finished)
        document["runs"][0] = {**document["runs"][0], "status": "planned", "metrics": {}}
        result = COMPARE.compare_runs(document)
        self.assertEqual(result["decision"], "insufficient-evidence")
        self.assertEqual(result["decisionReason"], "not-recorded")

    def test_absent_null_and_typed_conditions_stay_distinct(self):
        case = case_named("an explicit null is not the same as an absent value")
        result = COMPARE.compare_runs(build(case))
        self.assertEqual(result["comparability"]["reason"], "condition-unestablished")
        self.assertIn("frameStream", result["comparability"]["missingRequired"])
        self.assertEqual(result["decision"], "incomparable")

    def test_independence_must_be_declared_before_a_decision(self):
        case = case_named("a restart-scoped declaration keeps the pair values descriptive")
        result = COMPARE.compare_runs(build(case))
        self.assertEqual(result["independence"]["declared"], "restart-scoped")
        self.assertEqual(result["independence"]["inference"], "withheld")
        self.assertEqual(result["decision"], "insufficient-evidence")
        self.assertEqual(result["decisionReason"], "independence-unconfirmed")
        self.assertEqual(result["decisionBasis"], "independence")
        self.assertIn("restart-scoped", " ".join(result["warnings"]))

    def test_reports_the_sessions_that_contributed(self):
        document = build(CASES[0])
        document["blocks"] = 6
        result = COMPARE.compare_runs(document)
        self.assertEqual(result["independence"]["declaredSessions"], 6)
        self.assertEqual(result["independence"]["sessions"], 1)
        self.assertIn("one session", " ".join(result["warnings"]))

    def test_practice_provenance_and_exclusion_notes_reach_the_summary(self):
        case = case_named("an exclusion keeps the reason the reader wrote")
        result = COMPARE.compare_runs(build(case))
        self.assertEqual(result["evidence"], "synthetic")
        text = COMPARE.render(result)
        self.assertIn("Matched-run comparison (synthetic", text)
        self.assertIn("Practice data", text)
        self.assertIn("alt-tab stole focus", text)
        self.assertIn("Independence: declared", text)

    def test_permanent_upgrade_withholds_inference(self):
        case = case_named("a permanent upgrade is descriptive only")
        result = COMPARE.compare_runs(build(case))
        self.assertEqual(len(result["pairs"]), 0)
        self.assertIsNone(result["delta"])
        self.assertIsNone(result["interval"])
        self.assertEqual(result["independence"]["inference"], "withheld")
        self.assertIn("two groups, not matched pairs", result["independence"]["note"])
        self.assertEqual(result["guardrails"]["failed"], [])

    def test_extreme_values_stay_finite(self):
        document = dict(BASE)
        document.update({
            "evidence": "observed",
            "pairs": 2,
            "primaryMetric": {"id": "averageFps", "unit": "fps", "direction": "higher",
                              "minimumWorthwhile": 1},
            "runs": [
                {"id": "p1a", "pairId": "p1", "blockId": 1, "sequence": 1, "state": "A",
                 "status": "ok", "metrics": {"averageFps": 1e11}},
                {"id": "p1b", "pairId": "p1", "blockId": 1, "sequence": 2, "state": "B",
                 "status": "ok", "metrics": {"averageFps": 1e11 + 4}},
                {"id": "p2a", "pairId": "p2", "blockId": 1, "sequence": 2, "state": "A",
                 "status": "ok", "metrics": {"averageFps": 1e11 + 1}},
                {"id": "p2b", "pairId": "p2", "blockId": 1, "sequence": 1, "state": "B",
                 "status": "ok", "metrics": {"averageFps": 1e11 + 5}},
            ],
        })
        result = COMPARE.compare_runs(document)
        self.assertTrue(result["ok"], " ".join(result["errors"]))
        self.assertAlmostEqual(result["delta"]["mean"], 4.0, places=6)
        self.assertTrue(all(isinstance(value, float) or value is None
                            for value in (result["interval"]["lower"], result["interval"]["upper"])))
        json.dumps(result)

    def test_counted_unit_is_the_pair_not_the_capture(self):
        result = COMPARE.compare_runs(build(CASES[0]))
        self.assertEqual(result["counts"]["usable"], 8)
        self.assertEqual(result["delta"]["n"], 4)
        self.assertEqual(result["independence"]["unit"], "matched pair")

    def test_refuses_malformed_documents(self):
        for document in (None, [], {}, {**BASE, "runs": "nope"}):
            self.assertFalse(COMPARE.compare_runs(document)["ok"])
        empty = COMPARE.compare_runs({**BASE, "runs": []})
        self.assertFalse(empty["ok"])
        self.assertIn("at least one", " ".join(empty["errors"]))

    def test_cli_reads_bounded_local_files(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "comparison.json"

            def run(*args):
                return subprocess.run([sys.executable, "-B", str(SCRIPT), *args],
                                      capture_output=True, text=True, timeout=10)

            path.write_text(json.dumps(build(CASES[0])), encoding="utf-8")
            text = run(str(path))
            self.assertEqual(text.returncode, 0, text.stderr)
            self.assertIn("Decision: inconclusive", text.stdout)
            self.assertIn("95% interval (df 3):", text.stdout)
            self.assertIn("Independent unit: one matched pair", text.stdout)

            payload = run(str(path), "--json")
            parsed = json.loads(payload.stdout)
            self.assertEqual(parsed["decision"], "inconclusive")
            self.assertEqual(parsed["delta"]["n"], 4)
            self.assertEqual(parsed["comparability"]["reason"], "established")

            planned = build(CASES[0])
            planned["evidence"] = "planned"
            path.write_text(json.dumps(planned), encoding="utf-8")
            planned_result = json.loads(run(str(path), "--json").stdout)
            self.assertEqual(planned_result["decisionReason"], "not-recorded")

            path.write_text("{", encoding="utf-8")
            self.assertEqual(run(str(path)).returncode, 2)
            path.write_text('{"schemaVersion":1,"schemaVersion":1}', encoding="utf-8")
            self.assertEqual(run(str(path)).returncode, 2)
            # json.loads decodes \u0065vidence, so the duplicate must be refused here too.
            path.write_text('{"evidence":"observed","\\u0065vidence":"synthetic"}', encoding="utf-8")
            self.assertEqual(run(str(path)).returncode, 2)
            self.assertEqual(run(str(Path(directory) / "missing.json")).returncode, 2)
            path.write_bytes(b" " * (COMPARE.MAX_BYTES + 1))
            self.assertEqual(run(str(path)).returncode, 2)


if __name__ == "__main__":
    unittest.main()
