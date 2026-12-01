import shutil
import subprocess
import sys
import unittest
from pathlib import Path

FIXTURE_CHECKS = ("pc-sampling.tests.ps1", "pc-events.tests.ps1", "pc-hardware.tests.ps1")


@unittest.skipUnless(sys.platform == "win32", "Windows PowerShell fixture runner")
class PCDiagnosticsTests(unittest.TestCase):
    def run_fixture(self, executable):
        shell = shutil.which(executable)
        if shell is None:
            self.skipTest(f"{executable} unavailable")
        for name in FIXTURE_CHECKS:
            with self.subTest(fixture=name):
                fixture = Path(__file__).with_name(name)
                # The hardware fixture launches roughly twenty bounded child collectors
                # and one deliberate deadline stop, so hosted runners need more than the
                # shell-startup budget the older fixtures were written against. The limit
                # still guards a hang; it is not a claim about how long a section takes.
                result = subprocess.run(
                    [shell, "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(fixture)],
                    capture_output=True, text=True, timeout=150, check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_windows_powershell_fixtures(self):
        self.run_fixture("powershell")

    def test_powershell_7_fixtures(self):
        self.run_fixture("pwsh")
