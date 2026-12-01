import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).parent
FIXTURES = TESTS / "fixtures"
SCRIPT = TESTS.parent / "skills" / "pc-diagnostics" / "scripts" / "hardware_evidence.py"
spec = importlib.util.spec_from_file_location("hardware_evidence", SCRIPT)
evidence = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evidence)


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class CapacityContractTests(unittest.TestCase):
    def test_shared_golden_fixture(self):
        golden = fixture("battery-capacity-golden.json")
        for case in golden["cases"]:
            with self.subTest(case=case):
                self.assertEqual(
                    evidence.retained_percent(case["designWh"], case["fullChargeWh"]),
                    case["retainedPercent"],
                )

    def test_invalid_golden_cases_return_none(self):
        golden = fixture("battery-capacity-golden.json")
        for case in golden["invalid"]:
            with self.subTest(case=case):
                self.assertIsNone(evidence.retained_percent(case["designWh"], case["fullChargeWh"]))

    def test_rounding_is_half_up_like_the_site(self):
        self.assertEqual(evidence.round_half_up(73.65, 1), 73.7)
        self.assertEqual(evidence.round_half_up(73.64, 1), 73.6)
        self.assertEqual(evidence.retained_percent(99.9, 73.65), 73.7)

    def test_derived_figures(self):
        self.assertEqual(evidence.capacity_lost_wh(61.3, 45.2), 16.1)
        self.assertEqual(evidence.estimated_runtime_minutes(45.2, 9.5), 285)
        self.assertIsNone(evidence.estimated_runtime_minutes(45.2, 0))

    def test_bands_are_next_actions(self):
        self.assertIn("consumption", evidence.describe_retained(95))
        self.assertIn("backup", evidence.describe_retained(20))


class NormalizeTests(unittest.TestCase):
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
        derived = record["derived"]
        self.assertEqual(derived["device"], "battery-0")
        self.assertEqual(derived["designCapacityWh"], 61.3)
        self.assertEqual(derived["fullChargeCapacityWh"], 45.2)
        self.assertEqual(derived["retainedCapacityPercent"], 73.7)
        self.assertEqual(derived["capacityLostWh"], 16.1)

    def test_machine_without_a_battery_derives_nothing(self):
        record = evidence.normalize(fixture("hardware-battery-unavailable.json"))
        self.assertIsNone(record["derived"])
        report = evidence.render_markdown(record)
        self.assertIn("unavailable", report)
        self.assertNotIn("Retained capacity", report)

    def test_hostile_and_implausible_values_are_contained(self):
        record = evidence.normalize(fixture("hardware-thermal-nvidia.json"))
        report = evidence.render_markdown(record)
        self.assertNotIn("<script", report)
        self.assertIn("&lt;script&gt;", report)
        self.assertIn("out-of-range", report)
        memory = [item for item in record["observations"] if item["sensor"] == "memoryTemperature"][0]
        self.assertIsNone(memory["value"])

    def test_report_states_its_limits(self):
        report = evidence.render_markdown(evidence.normalize(fixture("hardware-storage.json")))
        self.assertIn("not a media scan", report)
        self.assertIn("not zero", report)
        self.assertIn("## Limits", report)

    def test_invalid_documents_are_rejected(self):
        base = fixture("hardware-storage.json")
        cases = [
            ({**base, "schemaVersion": 2}, "schemaVersion"),
            ({**base, "kind": "other"}, "kind"),
            ({**base, "section": "printer"}, "section"),
            ({**base, "observations": []}, "non-empty"),
            ({**base, "observations": [{**base["observations"][0], "availability": "maybe"}]}, "availability"),
            ({**base, "observations": [{**base["observations"][3], "value": "hot"}]}, "numeric"),
        ]
        for document, message in cases:
            with self.subTest(message=message):
                with self.assertRaises(evidence.EvidenceError) as caught:
                    evidence.normalize(document)
                self.assertIn(message, str(caught.exception))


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

    def test_capacity_rejects_zero_design(self):
        result = self.run_script("capacity", "--design", "0", "--full", "45.2")
        self.assertEqual(result.returncode, 2)
        self.assertIn("error:", result.stderr)

    def test_normalize_from_stdin(self):
        result = self.run_script("normalize", stdin=(FIXTURES / "hardware-storage.json").read_text(encoding="utf-8"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("# Hardware evidence: storage", result.stdout)

    def test_normalize_rejects_broken_json(self):
        result = self.run_script("normalize", stdin="{not json")
        self.assertEqual(result.returncode, 2)
        self.assertIn("not valid JSON", result.stderr)


class NativeCollectorContractTests(unittest.TestCase):
    """The collector is not run here; these checks describe its emitted shape."""

    def test_every_fixture_matches_the_documented_contract(self):
        for name in ("hardware-storage.json", "hardware-battery-capacity.json",
                     "hardware-battery-unavailable.json", "hardware-thermal-nvidia.json"):
            with self.subTest(fixture=name):
                document = fixture(name)
                evidence.validate(document)
                self.assertIn(document["section"], evidence.SECTIONS)


if __name__ == "__main__":
    unittest.main()
