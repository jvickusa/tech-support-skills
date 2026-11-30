import shutil
import subprocess
import sys
import unittest
from pathlib import Path

FIXTURE_CHECK = Path(__file__).with_name("pc-sampling.tests.ps1")


@unittest.skipUnless(sys.platform == "win32", "Windows PowerShell fixture runner")
class PCDiagnosticsTests(unittest.TestCase):
    def run_fixture(self, executable):
        shell = shutil.which(executable)
        if shell is None:
            self.skipTest(f"{executable} unavailable")
        result = subprocess.run(
            [shell, "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(FIXTURE_CHECK)],
            capture_output=True, text=True, timeout=25, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_windows_powershell_fixtures(self):
        self.run_fixture("powershell")

    def test_powershell_7_fixtures(self):
        self.run_fixture("pwsh")
