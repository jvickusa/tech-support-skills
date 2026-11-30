import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from test_collect import collect, ROOT

SKILL = ROOT / "skills/internet-diagnostics"
SPEC = importlib.util.spec_from_file_location("observations", SKILL / "scripts/observations.py")
observations = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(observations)
FIXTURE = (SKILL / "assets/observations-example.jsonl").read_bytes()


def encode(rows):
    return "\n".join(json.dumps(row) for row in rows).encode()


class ObservationTests(unittest.TestCase):
    def test_fixture_preserves_windows_and_groups_probes(self):
        result = observations.summarize(observations.parse(FIXTURE))
        self.assertEqual(result["timeline_flags"], [])
        self.assertEqual(result["window_status_counts"], {"ok": 1})
        self.assertEqual(result["rows"][0]["at"], "2026-11-30T01:03:00.000+00:00")
        loaded, unavailable = result["probe_series"]
        self.assertEqual(loaded["median_ms"], 94)
        self.assertEqual(loaded["outcomes"]["deadline"], 1)
        self.assertIsNone(loaded["p95_ms"])
        self.assertIsNone(unavailable["median_ms"])
        self.assertEqual(unavailable["outcomes"]["unavailable"], 1)

    def test_percentile_and_group_boundaries(self):
        probe = observations.parse(FIXTURE)[2]
        rows = [{**probe, "seq": idx, "rtt_ms": idx} for idx in range(1, 21)]
        rows.append({**probe, "seq": 22, "phase": "idle", "family": 6})
        first, second = observations.summarize(observations.parse(encode(rows)))["probe_series"]
        self.assertEqual((first["median_ms"], first["p95_ms"]), (10.5, 19))
        self.assertEqual(second["rtt_count"], 1)

    def test_support_excerpt_is_derived_from_one_validated_run(self):
        result = subprocess.run(
            [collect.sys.executable, str(SKILL / "scripts/observations.py"),
             str(SKILL / "assets/observations-example.jsonl"), "--support-run",
             "0123456789abcdef0123456789abcdef"],
            capture_output=True, encoding="utf-8", check=True,
        ).stdout
        self.assertIn("2026-11-30T01:03:01.000+00:00 to 2026-11-30T01:03:16.000+00:00", result)
        self.assertIn("deadline 1, reply 1. median 94 ms", result)
        self.assertIn("unavailable 1. RTT unavailable", result)
        self.assertIn("SYNTHETIC", result)
        self.assertNotIn("0123456789abcdef", result)

    def test_legacy_is_unknown_and_mixed_provenance_is_separate(self):
        probe = observations.parse(FIXTURE)[2]
        legacy = {key: value for key, value in probe.items() if key != "evidence"}
        legacy.update(v=1, seq=10)
        result = observations.summarize(observations.parse(encode([probe, legacy])))
        self.assertEqual(result["evidence_counts"], {"synthetic": 1, "unknown": 1})
        self.assertEqual(len(result["probe_series"]), 2)
        self.assertIn("UNKNOWN", observations.support_excerpt(result))
        for bad in [{**probe, "evidence": "unknown"}, {**legacy, "v": 2}, {**probe, "v": 1}]:
            with self.assertRaises(ValueError):
                observations.parse(encode([bad]))

    def test_clock_and_input_order_are_flagged(self):
        rows = observations.parse(FIXTURE)
        rows[1]["end"] = rows[0]["at"]
        rows[2]["at"] = rows[0]["at"]
        rows[4], rows[5] = rows[5], rows[4]
        flags = observations.summarize(observations.parse(encode(rows)))["timeline_flags"]
        self.assertEqual({item["issue"] for item in flags},
                         {"input_out_of_order", "wall_clock_backwards", "window_clock_mismatch"})

    def test_fractional_offsets_normalize_to_milliseconds(self):
        row = observations.parse(FIXTURE)[0]
        row["at"] = "2026-11-29T19:03:00.1-06:00"
        self.assertEqual(observations.parse(encode([row]))[0]["at"], "2026-11-30T01:03:00.100+00:00")
        self.assertEqual(observations.parse(FIXTURE.replace(b"\n", b"\r\n")), observations.parse(FIXTURE))

    def test_reject_invalid_and_duplicate_observations(self):
        row = observations.parse(FIXTURE)[2]
        for change in [{"at": "2026-11-29T00:00:00"}, {"at": "2026-11-31T00:00:00Z"},
                       {"at": "2026-11-30T00:00:00+00:99"},
                       {"rtt_ms": float("nan")}, {"rtt_ms": 1001}, {"rtt_ms": True},
                       {"outcome": "deadline"}, {"family": 4.0}, {"seq": True},
                       {"target": "<script>private</script>"}, {"kind": []}]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "line 1"):
                observations.parse(encode([{**row, **change}]))
        for data in [b"", b"\xff", b"x" * 1025, b"x" * 2_000_001, b"\n" * 4002,
                     FIXTURE + FIXTURE, FIXTURE.replace(b'"v":2', b'"v":2,"v":2')]:
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                observations.parse(data)

    def test_collector_preserves_raw_report_and_classifies_process_windows(self):
        def response(argv, **kwargs):
            kwargs["stdout"].write(b"private output 192.0.2.1")
            if argv[-1] == "192.0.2.1":
                raise KeyboardInterrupt
            return subprocess.CompletedProcess(argv, 0)

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "observations.jsonl"
            args = ["--gateway", "192.0.2.1", "--observations", str(path), "--phase", "load"]
            with patch.object(collect.platform, "system", return_value="Windows"), \
                 patch.object(collect.shutil, "which", return_value="tool"), \
                 patch.object(collect.subprocess, "run", side_effect=response) as run, \
                 contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(collect.main([*args, "--dry-run"]), 0)
                self.assertFalse(path.exists())
                out.truncate(0)
                out.seek(0)
                self.assertEqual(collect.main(args), 130)
                raw = json.loads(out.getvalue())
                self.assertTrue(raw["cancelled"])
                self.assertIn("private output", raw["observations"][0]["output"])
                payload = path.read_bytes()
                self.assertNotIn(b"192.0.2.1", payload)
                rows = observations.parse(payload)
                self.assertTrue(all(row["kind"] == "window" for row in rows))
                self.assertTrue(all(row["evidence"] == "collected" for row in rows))
                self.assertEqual((rows[-1]["series"], rows[-1]["status"], rows[-1]["phase"]),
                                 ("gateway-icmp", "cancelled", "load"))
                called = run.call_count
                with self.assertRaises(SystemExit) as error:
                    collect.main(args)
                self.assertEqual(error.exception.code, 2)
                self.assertEqual(run.call_count, called)
                self.assertEqual(path.read_bytes(), payload)
