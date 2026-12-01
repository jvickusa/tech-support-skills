import importlib.util
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).parent
FIXTURES = TESTS / "fixtures"
SCRIPT = TESTS.parent / "skills" / "pc-diagnostics" / "scripts" / "hardware_evidence.py"
spec = importlib.util.spec_from_file_location("hardware_evidence", SCRIPT)
evidence = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evidence)

FIXTURE_NAMES = (
    "hardware-storage.json",
    "hardware-battery-capacity.json",
    "hardware-battery-unavailable.json",
    "hardware-battery-multiple.json",
    "hardware-thermal-nvidia.json",
    "hardware-timeout.json",
)


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class CapacityContractTests(unittest.TestCase):
    def test_shared_golden_rounding_cases(self):
        golden = fixture("battery-capacity-golden.json")
        for case in golden["rounding"]:
            with self.subTest(case=case):
                self.assertEqual(
                    evidence.round_half_away_from_zero(case["value"], case["places"]),
                    case["expected"],
                )

    def test_negative_ties_round_away_from_zero(self):
        # The review's example: -4.6 Wh must not become -4.59 Wh.
        self.assertEqual(evidence.round_half_away_from_zero(-4.605, 2), -4.61)
        self.assertEqual(evidence.round_half_away_from_zero(-7.45, 1), -7.5)
        self.assertEqual(evidence.capacity_lost_wh(61.3, 49.8), 11.5)

    def test_shared_golden_retained_cases(self):
        golden = fixture("battery-capacity-golden.json")
        for case in golden["retained"]:
            with self.subTest(case=case):
                self.assertEqual(
                    evidence.retained_percent(case["designWh"], case["fullChargeWh"]),
                    case["retainedPercent"],
                )

    def test_retained_above_one_hundred_percent(self):
        self.assertEqual(evidence.retained_percent(60, 64), 106.7)
        self.assertEqual(evidence.retained_percent(60, 61.2), 102.0)

    def test_shared_golden_capacity_lost_cases(self):
        golden = fixture("battery-capacity-golden.json")
        for case in golden["capacityLost"]:
            with self.subTest(case=case):
                self.assertEqual(
                    evidence.capacity_lost_wh(case["designWh"], case["fullChargeWh"]),
                    case["capacityLostWh"],
                )

    def test_shared_golden_runtime_cases(self):
        golden = fixture("battery-capacity-golden.json")
        for case in golden["runtime"]:
            with self.subTest(case=case):
                self.assertEqual(
                    evidence.estimated_runtime_minutes(case["capacityWh"], case["drawW"]),
                    case["minutes"],
                )

    def test_shared_golden_milliwatt_hour_conversion(self):
        golden = fixture("battery-capacity-golden.json")
        for case in golden["milliwattHours"]:
            with self.subTest(case=case):
                self.assertEqual(
                    evidence.round_half_away_from_zero(case["mWh"] / 1000, 3),
                    case["wh"],
                )

    def test_shared_golden_comparisons(self):
        golden = fixture("battery-capacity-golden.json")
        for case in golden["comparisons"]:
            with self.subTest(case=case["name"]):
                result = evidence.compare_readings(
                    case["earlier"]["designWh"], case["earlier"]["fullChargeWh"],
                    case["later"]["designWh"], case["later"]["fullChargeWh"],
                    same_battery=case.get("confirmed", False),
                )
                self.assertEqual(result["earlierRetainedPercent"], case["earlierPercent"])
                self.assertEqual(result["laterRetainedPercent"], case["laterPercent"])
                self.assertEqual(result["comparable"], case["comparable"])
                if case["comparable"]:
                    self.assertEqual(result["changePoints"], case["changePoints"])
                    self.assertEqual(result["changeWh"], case["changeWh"])
                else:
                    self.assertEqual(result["reason"], case["reason"])
                    self.assertNotIn("changeWh", result)
                    self.assertNotIn("changePoints", result)

    def test_shared_golden_calculated_boundaries(self):
        # Calculated values, not direct inputs: a tie that only appears after the
        # arithmetic must resolve the same way in the site implementation.
        golden = fixture("battery-capacity-golden.json")
        for case in golden["calculated"]["retained"]:
            with self.subTest(case=case):
                self.assertEqual(
                    evidence.retained_percent(case["designWh"], case["fullChargeWh"]),
                    case["expected"],
                )
        for case in golden["calculated"]["capacityLost"]:
            with self.subTest(case=case):
                self.assertEqual(
                    evidence.capacity_lost_wh(case["designWh"], case["fullChargeWh"]),
                    case["expected"],
                )
        for case in golden["calculated"]["runtime"]:
            with self.subTest(case=case):
                self.assertEqual(
                    evidence.estimated_runtime_minutes(case["capacityWh"], case["drawW"]),
                    case["expected"],
                )

    def test_matching_design_is_not_same_battery(self):
        unconfirmed = evidence.compare_readings(61.3, 49.8, 61.3, 45.2)
        self.assertFalse(unconfirmed["comparable"])
        self.assertEqual(unconfirmed["reason"], "not-confirmed")
        self.assertNotIn("changeWh", unconfirmed)
        self.assertNotIn("changePoints", unconfirmed)

    def test_invalid_golden_cases_return_none(self):
        golden = fixture("battery-capacity-golden.json")
        for case in golden["invalid"]:
            with self.subTest(case=case):
                self.assertIsNone(evidence.retained_percent(case["designWh"], case["fullChargeWh"]))
                self.assertIsNone(evidence.capacity_lost_wh(case["designWh"], case["fullChargeWh"]))

    def test_nonfinite_and_boolean_inputs_are_not_numbers(self):
        self.assertIsNone(evidence.retained_percent(math.nan, 50))
        self.assertIsNone(evidence.retained_percent(50, math.inf))
        self.assertIsNone(evidence.retained_percent(True, 50))
        self.assertIsNone(evidence.round_half_away_from_zero(math.nan, 1))
        self.assertIsNone(evidence.round_half_away_from_zero(True, 1))
        self.assertIsNone(evidence.estimated_runtime_minutes(50, 0))

    def test_comparison_needs_the_earlier_design_figure(self):
        missing = evidence.compare_readings(0, 49.8, 61.3, 45.2)
        self.assertFalse(missing["comparable"])
        self.assertEqual(missing["reason"], "missing-figure")
        self.assertNotIn("changeWh", missing)


class NormalizeTests(unittest.TestCase):
    def test_every_fixture_states_its_origin(self):
        for name in FIXTURE_NAMES:
            with self.subTest(fixture=name):
                record = evidence.normalize(fixture(name))
                if name == "hardware-timeout.json":
                    self.assertEqual(record["provenance"]["origin"], "collected")
                    self.assertFalse(record["provenance"]["synthetic"])
                    continue
                self.assertEqual(record["provenance"]["origin"], "synthetic")
                self.assertTrue(record["provenance"]["synthetic"])
                self.assertIn("synthetic fixture", evidence.render_markdown(record))

    def test_storage_record_preserves_availability(self):
        record = evidence.normalize(fixture("hardware-storage.json"))
        self.assertEqual(record["source"]["status"], "partial")
        self.assertEqual(record["counts"]["permission_denied"], 1)
        denied = [item for item in record["observations"] if item["availability"] == "permission_denied"]
        self.assertEqual(len(denied), 1)
        self.assertIsNone(denied[0]["value"])

    def test_zero_is_an_observed_reading(self):
        record = evidence.normalize(fixture("hardware-storage.json"))
        wear = [item for item in record["observations"] if item["sensor"] == "wear"][0]
        self.assertEqual(wear["availability"], "observed")
        self.assertEqual(wear["value"], 0.0)

    def test_missing_counter_is_not_zero(self):
        record = evidence.normalize(fixture("hardware-storage.json"))
        errors = [item for item in record["observations"] if item["sensor"] == "readErrorsTotal"][0]
        self.assertEqual(errors["availability"], "unavailable")
        self.assertIsNone(errors["value"])

    def test_degrees_unit_is_normalized(self):
        record = evidence.normalize(fixture("hardware-storage.json"))
        temperatures = [item for item in record["observations"] if item["unit"] == "\u00b0C"]
        self.assertEqual(len(temperatures), 1)

    def test_battery_capacity_is_derived_in_watt_hours(self):
        record = evidence.normalize(fixture("hardware-battery-capacity.json"))
        batteries = record["derived"]["batteries"]
        self.assertEqual(len(batteries), 1)
        derived = batteries[0]
        self.assertEqual(derived["device"], "battery-0")
        self.assertEqual(derived["designCapacityWh"], 61.3)
        self.assertEqual(derived["fullChargeCapacityWh"], 45.2)
        self.assertEqual(derived["retainedCapacityPercent"], 73.7)
        self.assertEqual(derived["capacityLostWh"], 16.1)

    def test_multiple_batteries_are_kept_and_incomplete_ones_are_named(self):
        record = evidence.normalize(fixture("hardware-battery-multiple.json"))
        derived = record["derived"]
        self.assertEqual([item["device"] for item in derived["batteries"]], ["battery-0"])
        reasons = {item["device"]: item for item in derived["incomplete"]}
        self.assertEqual(reasons["battery-1"]["reason"], "unusable-source")
        self.assertEqual(reasons["battery-1"]["availabilities"]["fullChargeCapacity"], "unavailable")
        self.assertEqual(reasons["battery-2"]["reason"], "unusable-source")
        self.assertEqual(reasons["battery-2"]["availabilities"]["designCapacity"], "unsupported")
        report = evidence.render_markdown(record)
        self.assertIn("battery-1", report)
        self.assertIn("battery-2", report)
        self.assertIn("fullChargeCapacity unavailable", report)
        self.assertIn("designCapacity unsupported", report)

    def test_unsupported_sentinel_produces_no_ratio(self):
        record = evidence.normalize(fixture("hardware-battery-multiple.json"))
        self.assertNotIn("battery-2", [item["device"] for item in record["derived"]["batteries"]])
        for item in record["observations"]:
            if item["device"] == "battery-2":
                self.assertEqual(item["availability"], "unsupported")
                self.assertIsNone(item["value"])

    def test_machine_without_a_battery_derives_nothing(self):
        record = evidence.normalize(fixture("hardware-battery-unavailable.json"))
        self.assertIsNone(record["derived"])
        report = evidence.render_markdown(record)
        self.assertIn("unavailable", report)
        self.assertNotIn("Reported share of design", report)

    def test_implausible_capacity_is_flagged_and_never_derived(self):
        document = fixture("hardware-battery-capacity.json")
        for observation in document["observations"]:
            if observation["sensor"] == "fullChargeCapacity":
                observation["value"] = 4_500_000_000
        record = evidence.normalize(document)
        flagged = [item for item in record["observations"] if item["sensor"] == "fullChargeCapacity"][0]
        self.assertEqual(flagged["flags"], ["out-of-range"])
        self.assertEqual(record["derived"]["batteries"], [])
        self.assertTrue(record["derived"]["incomplete"])

    def test_hostile_and_implausible_values_are_contained(self):
        record = evidence.normalize(fixture("hardware-thermal-nvidia.json"))
        report = evidence.render_markdown(record)
        self.assertNotIn("<script", report)
        self.assertIn("&lt;script&gt;", report)
        self.assertIn("out-of-range", report)
        memory = [item for item in record["observations"] if item["sensor"] == "memoryTemperature"][0]
        self.assertIsNone(memory["value"])

    def test_top_level_metadata_is_escaped(self):
        record = evidence.normalize(fixture("hardware-timeout.json"))
        report = evidence.render_markdown(record)
        self.assertNotIn("<script", report)
        self.assertIn("&lt;script&gt;", report)
        self.assertIn("Evidence origin: collected", report)

    def test_timeout_status_is_preserved(self):
        record = evidence.normalize(fixture("hardware-timeout.json"))
        self.assertEqual(record["source"]["status"], "timeout")
        errors = [item for item in record["observations"] if item["availability"] == "error"]
        self.assertEqual(len(errors), 2)
        report = evidence.render_markdown(record)
        self.assertIn("Section status: timeout", report)

    def test_report_states_its_limits(self):
        report = evidence.render_markdown(evidence.normalize(fixture("hardware-storage.json")))
        self.assertIn("not a media scan", report)
        self.assertIn("not zero", report)
        self.assertIn("## Limits", report)

    def test_invalid_documents_are_rejected(self):
        base = fixture("hardware-storage.json")
        first = base["observations"][0]
        cases = [
            ({**base, "schemaVersion": 2}, "schemaVersion"),
            ({**base, "kind": "other"}, "kind"),
            ({**base, "section": "printer"}, "Unknown section"),
            ({**base, "observations": []}, "non-empty"),
            ({**base, "observations": [{**first, "availability": "maybe"}]}, "availability"),
            ({**base, "observations": [{**first, "unit": "percent", "value": "hot"}]}, "numeric"),
            ({**base, "observations": [{**first, "availability": "unavailable"}]}, "disagree"),
            ({**base, "observations": [{**first, "id": 7}]}, "must be a string"),
            ({**base, "observations": [{**first, "sensor": ""}]}, "must not be empty"),
            ({**base, "observations": [{**first, "unit": "percent", "value": None}]}, "observed but carries no value"),
            ({**base, "observations": [first, dict(first)]}, "Duplicate observation"),
            ({**base, "evidenceSource": "guessed"}, "evidenceSource"),
            ({**base, "elevated": "no"}, "boolean"),
            ({**base, "capturedAtUtc": "x" * 65}, "capturedAtUtc"),
            ({**base, "status": "fine"}, "status"),
        ]
        for document, message in cases:
            with self.subTest(message=message):
                with self.assertRaises(evidence.EvidenceError) as caught:
                    evidence.normalize(document)
                self.assertIn(message, str(caught.exception))

    def test_observation_and_text_bounds_are_enforced(self):
        base = fixture("hardware-storage.json")
        first = base["observations"][0]
        too_many = [{**first, "id": f"row-{index}"} for index in range(evidence.MAX_OBSERVATIONS + 1)]
        with self.assertRaises(evidence.EvidenceError):
            evidence.normalize({**base, "observations": too_many})
        with self.assertRaises(evidence.EvidenceError):
            evidence.normalize({**base, "observations": [{**first, "sensor": "s" * 500}]})

    def test_conflicting_capacity_readings_are_not_derived(self):
        document = fixture("hardware-battery-capacity.json")
        design = [item for item in document["observations"] if item["sensor"] == "designCapacity"][0]
        document["observations"].append(
            {**design, "id": "battery-0-designCapacity-again", "value": 58000}
        )
        record = evidence.normalize(document)
        self.assertEqual(record["derived"]["batteries"], [])
        reasons = {item["device"]: item for item in record["derived"]["incomplete"]}
        self.assertEqual(reasons["battery-0"]["reason"], "duplicate-capacity")
        self.assertEqual(reasons["battery-0"]["sensors"], ["designCapacity"])
        self.assertIn("conflicting designCapacity", evidence.render_markdown(record))

    def test_collector_notes_and_coverage_survive_normalization(self):
        document = fixture("hardware-storage.json")
        document["notes"] = [
            "Device enumeration stopped at the 16 device bound; additional disks were not listed.",
            "  spaced   note  ",
        ]
        record = evidence.normalize(document)
        self.assertEqual(
            record["notes"][0],
            "Device enumeration stopped at the 16 device bound; additional disks were not listed.",
        )
        self.assertEqual(record["notes"][1], "spaced note")
        report = evidence.render_markdown(record)
        self.assertIn("## Collector notes", report)
        self.assertIn("16 device bound", report)
        self.assertIn("some readings were not collected", report)

    def test_serial_numbers_stay_local(self):
        document = fixture("hardware-storage.json")
        for index, serial in ((0, "S4EVNX0R123456"), (1, "OTHER-SERIAL-99")):
            document["observations"].append({
                "id": f"disk-{index}-serial", "device": f"disk-{index}", "sensor": "serial",
                "kind": "identity", "unit": "state", "value": serial,
                "availability": "observed", "source": "Get-PhysicalDisk",
            })
        record = evidence.normalize(document)
        serials = [item for item in record["observations"] if item["sensor"] == "serial"]
        self.assertEqual([item["value"] for item in serials], ["serial-1", "serial-2"])
        self.assertTrue(all(item["redacted"] == "serial" for item in serials))
        report = evidence.render_markdown(record)
        self.assertNotIn("S4EVNX0R123456", report)
        self.assertNotIn("OTHER-SERIAL-99", report)
        self.assertIn("serial-1", report)

    def test_markdown_link_and_image_syntax_stays_inert(self):
        document = fixture("hardware-thermal-nvidia.json")
        first = dict(document["observations"][0])
        first["sensor"] = "[click](https://example.invalid)"
        first["note"] = "![x](https://example.invalid/p.png)"
        document["observations"][0] = first
        report = evidence.render_markdown(evidence.normalize(document))
        self.assertNotIn("[click](https://example.invalid)", report)
        self.assertNotIn("![x](", report)
        self.assertIn(r"\[click\]", report)

    def test_nonfinite_and_boolean_values_are_rejected_for_any_unit(self):
        base = fixture("hardware-storage.json")
        first = base["observations"][0]
        for unit in ("state", "percent", "mWh"):
            with self.subTest(unit=unit):
                with self.assertRaises(evidence.EvidenceError) as caught:
                    evidence.normalize(
                        {**base, "observations": [{**first, "unit": unit, "value": float("inf")}]}
                    )
                self.assertIn("non-finite", str(caught.exception))
        with self.assertRaises(evidence.EvidenceError) as caught:
            evidence.normalize({**base, "observations": [{**first, "unit": "state", "value": True}]})
        self.assertIn("boolean", str(caught.exception))

    def test_long_untrusted_text_is_truncated_not_dropped(self):
        base = fixture("hardware-storage.json")
        first = dict(base["observations"][0])
        first["sensor"] = "s" * evidence.MAX_TEXT_LENGTH
        record = evidence.normalize({**base, "observations": [first]})
        self.assertLessEqual(len(record["observations"][0]["sensor"]), evidence.MAX_TEXT_LENGTH)


class DocumentParsingTests(unittest.TestCase):
    def test_duplicate_json_keys_are_rejected(self):
        with self.assertRaises(evidence.EvidenceError) as caught:
            evidence.load_document('{"kind": "hardware", "kind": "hardware"}')
        self.assertIn("Duplicate JSON key", str(caught.exception))

    def test_nonfinite_json_numbers_are_rejected(self):
        for literal in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(literal=literal):
                with self.assertRaises(evidence.EvidenceError) as caught:
                    evidence.load_document('{"kind": "hardware", "value": %s}' % literal)
                self.assertIn("Non-finite", str(caught.exception))

    def test_oversized_input_is_rejected_before_parsing(self):
        with self.assertRaises(evidence.EvidenceError) as caught:
            evidence.load_document(" " * (evidence.MAX_INPUT_BYTES + 1))
        self.assertIn("exceeds", str(caught.exception))


class CommandLineTests(unittest.TestCase):
    def run_script(self, *arguments, stdin=None):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *arguments],
            capture_output=True, text=True, timeout=30, check=False, input=stdin,
        )

    def test_capacity_success(self):
        result = self.run_script("capacity", "--design", "61.3", "--full", "45.2")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("retainedCapacityPercent: 73.7", result.stdout)
        self.assertIn("capacityLostWh: 16.1", result.stdout)
        self.assertNotIn("interpretation", result.stdout)

    def test_capacity_reports_signed_comparison(self):
        result = self.run_script(
            "capacity", "--design", "61.3", "--full", "45.2",
            "--earlier-design", "61.3", "--earlier-full", "49.8",
            "--same-battery", "--format", "json",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["comparison"]["comparable"])
        self.assertEqual(report["comparison"]["changePoints"], -7.5)
        self.assertEqual(report["comparison"]["changeWh"], -4.6)

    def test_capacity_needs_same_battery_confirmation(self):
        result = self.run_script(
            "capacity", "--design", "61.3", "--full", "45.2",
            "--earlier-design", "61.3", "--earlier-full", "49.8",
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("--same-battery", result.stderr)

    def test_capacity_needs_an_earlier_design_figure(self):
        result = self.run_script("capacity", "--design", "61.3", "--full", "45.2", "--earlier-full", "49.8")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--earlier-design", result.stderr)

    def test_capacity_rejects_zero_and_nonfinite_design(self):
        for value in ("0", "-3", "nan", "inf"):
            with self.subTest(value=value):
                result = self.run_script("capacity", "--design", value, "--full", "45.2")
                self.assertEqual(result.returncode, 2)
                self.assertIn("error:", result.stderr)

    def test_normalize_from_stdin(self):
        result = self.run_script("normalize", stdin=(FIXTURES / "hardware-storage.json").read_text(encoding="utf-8"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("# Hardware evidence: storage", result.stdout)

    def test_normalize_json_output_is_finite(self):
        result = self.run_script("normalize", "--format", "json",
                                 stdin=(FIXTURES / "hardware-battery-multiple.json").read_text(encoding="utf-8"))
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads(result.stdout)
        self.assertEqual(record["provenance"]["origin"], "synthetic")

    def test_normalize_rejects_broken_json(self):
        result = self.run_script("normalize", stdin="{not json")
        self.assertEqual(result.returncode, 2)
        self.assertIn("not valid JSON", result.stderr)

    def test_normalize_rejects_an_unsupported_document(self):
        result = self.run_script("normalize", stdin=json.dumps({"schemaVersion": 9, "kind": "hardware"}))
        self.assertEqual(result.returncode, 2)
        self.assertIn("schemaVersion", result.stderr)

    def test_normalize_rejects_duplicate_keys_and_bad_encoding(self):
        duplicate = self.run_script("normalize", stdin='{"kind": "hardware", "kind": "hardware"}')
        self.assertEqual(duplicate.returncode, 2)
        self.assertIn("Duplicate JSON key", duplicate.stderr)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.json"
            path.write_bytes(b"\xff\xfe{\x00")
            result = self.run_script("normalize", "--input", str(path))
            self.assertEqual(result.returncode, 2)
            self.assertIn("UTF-8", result.stderr)

    def test_invalid_arguments_exit_non_zero(self):
        result = self.run_script("capacity", "--design", "61.3")
        self.assertEqual(result.returncode, 2)
        result = self.run_script("nonsense")
        self.assertEqual(result.returncode, 2)


class NativeCollectorContractTests(unittest.TestCase):
    """The collector is not run here; these checks describe its emitted shape."""

    def test_every_fixture_matches_the_documented_contract(self):
        for name in FIXTURE_NAMES:
            with self.subTest(fixture=name):
                document = fixture(name)
                evidence.validate(document)
                self.assertIn(document["section"], evidence.SECTIONS)


if __name__ == "__main__":
    unittest.main()
