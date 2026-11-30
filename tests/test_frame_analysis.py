import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/game-diagnostic/scripts/frame-analysis.py"
SPEC = importlib.util.spec_from_file_location("frame_analysis", SCRIPT)
FRAME = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(FRAME)
GOLDEN = json.loads((ROOT / "tests/fixtures/frame-timing.json").read_text(encoding="utf-8"))


class FrameAnalysisTests(unittest.TestCase):
    def test_website_golden_vectors(self):
        for case in GOLDEN["calculations"]:
            with self.subTest(case=case["name"]):
                intervals = [float(value) if value is not None else float("nan")
                             for count, value in case["groups"] for _ in range(count)]
                target = case["target"] if case["target"] is not None else float("nan")
                result = FRAME.summarize(intervals, target)
                self.assertEqual(result["invalid"], case["invalid"])
                self.assertEqual(result["budget"], case["budget"])
                if case["summary"] is None:
                    self.assertIsNone(result["summary"])
                    continue
                for key, expected in case["summary"].items():
                    if expected is None:
                        self.assertIsNone(result["summary"][key])
                    else:
                        self.assertAlmostEqual(result["summary"][key], expected, places=10)

    def test_cli_and_error_contract(self):
        payload = {"format": "frame-intervals-v1", "unit": "ms", "evidence": "synthetic",
                   "intervalKind": "cpu-start", "frameKind": "application",
                   "intervals": [10, None, 40]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "frames.json"

            def run(action, *args):
                return subprocess.run([sys.executable, "-B", str(SCRIPT), action, str(path), *args],
                                      capture_output=True, text=True, timeout=10)

            path.write_text(json.dumps(payload), encoding="utf-8")
            inspected = run("inspect", "--json")
            self.assertEqual(inspected.returncode, 0, inspected.stderr)
            self.assertEqual(json.loads(inspected.stdout)["invalid"], 1)
            summary = run("summarize", "--target-fps", "100", "--json")
            self.assertEqual(summary.returncode, 0, summary.stderr)
            result = json.loads(summary.stdout)
            self.assertEqual(result["evidence"], "synthetic")
            self.assertEqual(result["summary"]["overCount"], 1)
            self.assertIn("Exact-count 1% low: 25.000 FPS", run("summarize").stdout)
            self.assertEqual(run("summarize", "--target-fps", "nan").returncode, 2)

            for malformed in ("{", '{"unit":"ms","unit":"ms"}', json.dumps({**payload, "unit": "s"}),
                              json.dumps({**payload, "intervalKind": "overlay-average"}),
                              json.dumps({**payload, "intervals": [True]}),
                              json.dumps({**payload, "intervals": [float("nan")]})):
                path.write_text(malformed, encoding="utf-8")
                failure = run("inspect", "--json")
                self.assertEqual(failure.returncode, 2, failure.stderr)
                self.assertEqual(failure.stdout, "")

            path.write_text(json.dumps({**payload, "intervals": [0] * (FRAME.MAX_ROWS + 1)}))
            self.assertEqual(run("inspect").returncode, 2)
            path.write_bytes(b" " * (FRAME.MAX_BYTES + 1))
            self.assertEqual(run("inspect").returncode, 2)
