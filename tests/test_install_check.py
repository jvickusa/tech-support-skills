import json
from contextlib import redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check-install.py"
spec = spec_from_file_location("check_install", SCRIPT)
check_install = module_from_spec(spec)
spec.loader.exec_module(check_install)

SKILL = "pc-diagnostics"


def make_skill(root, name=SKILL, *, skill_md=True, references=True, license_file=True):
    directory = Path(root) / name
    directory.mkdir(parents=True, exist_ok=True)
    if skill_md:
        (directory / "SKILL.md").write_text(f"---\nname: {name}\n---\n\n# {name}\n", encoding="utf-8")
    if references:
        (directory / "references").mkdir(exist_ok=True)
        (directory / "references" / "windows.md").write_text("read-only\n", encoding="utf-8")
    if license_file:
        (directory / "LICENSE").write_text("MIT\n", encoding="utf-8")
    return directory


class InstallCheck(unittest.TestCase):
    def setUp(self):
        self._temp = TemporaryDirectory()
        root = Path(self._temp.name)
        self.folder = root / "work"
        self.home = root / "home"
        self.folder.mkdir()
        self.home.mkdir()

    def tearDown(self):
        self._temp.cleanup()

    def run_check(self, *extra):
        output = StringIO()
        with redirect_stdout(output):
            code = check_install.main(["--folder", str(self.folder), "--home", str(self.home), *extra])
        return code, output.getvalue()

    def test_reports_nothing_when_no_roots_exist(self):
        code, text = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("No skill folders found", text)
        self.assertIn("documented locations only", text)

    def test_complete_project_install_and_zero_exit(self):
        make_skill(self.folder / ".agents" / "skills")
        code, text = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("Codex project: pc-diagnostics", text)
        self.assertIn("complete", text)

    def test_personal_install_is_checked(self):
        make_skill(self.home / ".claude" / "skills")
        code, text = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("Claude Code personal", text)

    def test_missing_skill_md_is_a_problem(self):
        make_skill(self.folder / ".agents" / "skills", skill_md=False)
        code, text = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("missing SKILL.md", text)

    def test_missing_licence_is_a_problem(self):
        make_skill(self.folder / ".agents" / "skills", license_file=False)
        code, text = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("missing license file", text)

    def test_nested_copy_is_reported(self):
        directory = make_skill(self.folder / ".agents" / "skills")
        make_skill(directory, name=SKILL)
        code, text = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("nested copy", text)

    def test_duplicate_across_scopes_is_reported(self):
        make_skill(self.folder / ".agents" / "skills")
        make_skill(self.home / ".agents" / "skills")
        code, text = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("duplicate copy", text)

    def test_name_mismatch_is_reported(self):
        directory = make_skill(self.folder / ".agents" / "skills")
        (directory / "SKILL.md").write_text("---\nname: disk-cleanup\n---\n", encoding="utf-8")
        code, text = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("differs from folder", text)

    def test_unrelated_skill_folders_are_counted_but_not_inspected(self):
        make_skill(self.folder / ".agents" / "skills", name="not-a-skill", references=False, license_file=False)
        code, text = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("No skill folders found", text)
        self.assertIn("1 other skill folder(s)", text)
        self.assertNotIn("not-a-skill", text)

    def test_only_documented_roots_are_read(self):
        outside = Path(self._temp.name) / "elsewhere" / SKILL
        outside.mkdir(parents=True)
        (outside / "SKILL.md").write_text("---\nname: pc-diagnostics\n---\n", encoding="utf-8")
        code, text = self.run_check()
        self.assertEqual(code, 0)
        self.assertNotIn("elsewhere", text)

    def test_json_output_is_machine_readable(self):
        make_skill(self.folder / ".agents" / "skills")
        code, text = self.run_check("--json")
        self.assertEqual(code, 0)
        payload = json.loads(text)
        self.assertFalse(payload["none_found"])
        self.assertEqual(payload["problems"], 0)
        self.assertEqual(payload["installed"][0]["skill"], SKILL)
        self.assertIn(str(self.folder), " ".join(payload["checked_roots"]))

    def test_invalid_paths_exit_with_usage_error(self):
        with self.assertRaises(SystemExit) as raised:
            with redirect_stdout(StringIO()):
                check_install.main(["--folder", str(self.folder / "absent"), "--home", str(self.home)])
        self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
