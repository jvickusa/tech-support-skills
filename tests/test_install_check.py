import json
import os
import subprocess
import unittest
from contextlib import redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check-install.py"
spec = spec_from_file_location("check_install", SCRIPT)
check_install = module_from_spec(spec)
spec.loader.exec_module(check_install)

SKILL = "pc-diagnostics"


def make_skill(root, name=SKILL, *, skill_md=True, references=True, license_file=True, description=True, frontmatter=True):
    directory = Path(root) / name
    directory.mkdir(parents=True, exist_ok=True)
    if skill_md:
        if frontmatter:
            desc = "Diagnose a slow Windows PC with read-only checks.\n" if description else ""
            body = f"---\nname: {name}\n{('description: ' + desc) if desc else ''}---\n\n# {name}\n"
        else:
            body = f"# {name}\n"
        (directory / "SKILL.md").write_text(body, encoding="utf-8")
    if references:
        (directory / "references").mkdir(exist_ok=True)
        (directory / "references" / "windows.md").write_text("read-only\n", encoding="utf-8")
    if license_file:
        (directory / "LICENSE").write_text("MIT\n", encoding="utf-8")
    return directory


def make_link(target, link):
    """Create a symlink, or a Windows junction for directories. Skip when unsupported."""
    Path(link).parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(target, link, target_is_directory=Path(target).is_dir())
        return "symlink"
    except (OSError, NotImplementedError):
        if os.name == "nt" and Path(target).is_dir():
            result = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(target)],
                capture_output=True, text=True,
            )
            if result.returncode == 0:
                return "junction"
        raise unittest.SkipTest("this filesystem cannot create links without elevation")


class InstallCheck(unittest.TestCase):
    def setUp(self):
        self._temp = TemporaryDirectory()
        root = Path(self._temp.name)
        self.folder = root / "work"
        self.home = root / "home"
        self.outside = root / "outside"
        self.folder.mkdir()
        self.home.mkdir()
        self.outside.mkdir()

    def tearDown(self):
        self._temp.cleanup()

    def run_check(self, *extra):
        output = StringIO()
        with redirect_stdout(output):
            code = check_install.main(["--folder", str(self.folder), "--home", str(self.home), *extra])
        return code, output.getvalue()

    def payload(self):
        code, text = self.run_check("--json")
        return code, json.loads(text)

    def test_reports_nothing_when_no_roots_exist(self):
        code, text = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("Inspection status: none-found", text)
        self.assertIn("No released skill folders found", text)
        self.assertIn("documented locations only", text)

    def test_complete_project_install_and_zero_exit(self):
        make_skill(self.folder / ".agents" / "skills")
        code, text = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("Codex project: pc-diagnostics [complete]", text)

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

    def test_missing_description_is_a_problem(self):
        make_skill(self.folder / ".agents" / "skills", description=False)
        code, text = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("no description metadata", text)

    def test_missing_frontmatter_is_a_problem(self):
        make_skill(self.folder / ".agents" / "skills", frontmatter=False)
        code, text = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("no leading frontmatter block", text)

    def test_nested_copy_is_reported(self):
        directory = make_skill(self.folder / ".agents" / "skills")
        make_skill(directory, name=SKILL)
        code, text = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("nested copy", text)

    def test_same_agent_copies_in_two_scopes_conflict(self):
        make_skill(self.folder / ".agents" / "skills")
        make_skill(self.home / ".agents" / "skills")
        code, payload = self.payload()
        self.assertEqual(code, 1)
        self.assertEqual(len(payload["same_agent_conflicts"]), 1)
        self.assertIn("same agent has copies", payload["installed"][0]["findings"][0])

    def test_one_skill_for_two_agents_is_reuse_not_a_conflict(self):
        make_skill(self.folder / ".agents" / "skills")
        make_skill(self.folder / ".claude" / "skills")
        code, payload = self.payload()
        self.assertEqual(code, 0)
        self.assertEqual(payload["same_agent_conflicts"], [])
        self.assertEqual([entry["skill"] for entry in payload["cross_agent_reuse"]], [SKILL])
        self.assertTrue(any("reuse" in note for entry in payload["installed"] for note in entry["notes"]))

    def test_name_mismatch_is_reported(self):
        directory = make_skill(self.folder / ".agents" / "skills")
        (directory / "SKILL.md").write_text("---\nname: disk-cleanup\ndescription: x\n---\n", encoding="utf-8")
        code, text = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("differs from folder", text)

    def test_unrelated_skill_folders_are_counted_but_not_inspected(self):
        make_skill(self.folder / ".agents" / "skills", name="not-a-skill", references=False, license_file=False)
        code, text = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("No released skill folders found", text)
        self.assertIn("1 other skill folder(s)", text)
        self.assertNotIn("not-a-skill", text)

    def test_unrelated_linked_skill_is_counted_but_not_inspected(self):
        target = self.outside / "some-other-skill"
        make_skill(target.parent, name="some-other-skill", references=False, license_file=False)
        make_link(target, self.home / ".claude" / "skills" / "some-other-skill")
        code, payload = self.payload()
        self.assertEqual(code, 0)
        self.assertEqual(payload["installed"], [])
        self.assertEqual(payload["other_skill_folders"], 1)
        self.assertEqual(payload["status"], "none-found")

    def test_only_documented_roots_are_read(self):
        outside = self.outside / "skills" / SKILL
        make_skill(outside.parent)
        code, text = self.run_check()
        self.assertEqual(code, 0)
        self.assertNotIn(str(self.outside), text)

    def test_linked_skill_folder_is_reported_not_followed(self):
        target = self.outside / SKILL
        make_skill(target.parent)
        make_link(target, self.folder / ".agents" / "skills" / SKILL)
        code, payload = self.payload()
        self.assertEqual(code, 0)
        entry = payload["installed"][0]
        self.assertEqual(entry["status"], "linked")
        self.assertTrue(any("not inspected" in note for note in entry["notes"]))
        self.assertEqual(entry["findings"], [])

    def test_linked_root_is_reported_and_not_followed(self):
        target = self.outside / "skills"
        make_skill(target)
        root = self.folder / ".agents" / "skills"
        root.parent.mkdir(parents=True)
        make_link(target, root)
        code, payload = self.payload()
        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "incomplete")
        self.assertEqual(len(payload["linked_roots"]), 1)
        self.assertEqual(payload["installed"], [])
        self.assertTrue(any("not followed" in (note or "") for note in [payload["root_states"][1]["note"]]))

    def test_broken_link_is_a_problem(self):
        root = self.home / ".agents" / "skills"
        root.mkdir(parents=True)
        target = self.outside / "removed-skill"
        make_skill(target.parent, name="removed-skill")
        make_link(target, root / SKILL)
        (target / "SKILL.md").unlink()
        (target / "LICENSE").unlink()
        (target / "references" / "windows.md").unlink()
        (target / "references").rmdir()
        target.rmdir()
        code, payload = self.payload()
        self.assertEqual(code, 1)
        self.assertIn("broken link", payload["installed"][0]["findings"][0])

    def test_link_inside_a_skill_is_reported(self):
        directory = make_skill(self.folder / ".agents" / "skills", references=False)
        target = self.outside / "shared-references"
        target.mkdir()
        (target / "windows.md").write_text("outside\n", encoding="utf-8")
        make_link(target, directory / "references")
        code, payload = self.payload()
        self.assertEqual(code, 0)
        entry = payload["installed"][0]
        self.assertEqual(entry["status"], "linked")
        self.assertTrue(any("references is a link" in note for note in entry["notes"]))
        self.assertNotIn("missing references", " ".join(entry["findings"]))

    def test_non_directory_root_is_reported_unreadable(self):
        root = self.home / ".agents" / "skills"
        root.parent.mkdir(parents=True)
        root.write_text("not a folder\n", encoding="utf-8")
        code, payload = self.payload()
        self.assertEqual(code, 1)
        self.assertIn(str(root), payload["unreadable_roots"])

    def test_status_unavailable_when_every_root_fails(self):
        for parent in (self.home / ".agents", self.home / ".claude", self.home / ".config" / "opencode", self.home / ".gemini"):
            parent.mkdir(parents=True, exist_ok=True)
            (parent / "skills").write_text("x\n", encoding="utf-8")
        code, payload = self.payload()
        self.assertEqual(code, 1)
        self.assertEqual(payload["status"], "unavailable")

    def test_json_output_is_machine_readable(self):
        make_skill(self.folder / ".agents" / "skills")
        code, payload = self.payload()
        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "inspection-completed")
        self.assertEqual(payload["coverage"], "complete")
        self.assertEqual(payload["uninspected_roots"], [])
        self.assertFalse(payload["none_found"])
        self.assertEqual(payload["problems"], 0)
        self.assertEqual(payload["installed"][0]["skill"], SKILL)
        self.assertIn(str(self.folder), " ".join(payload["checked_roots"]))
        self.assertIn("not package validation", payload["limits"])

    def test_directory_link_is_classified_not_skipped(self):
        target = self.outside / SKILL
        make_skill(target.parent)
        make_link(target, self.folder / ".agents" / "skills" / SKILL)
        code, payload = self.payload()
        self.assertEqual(code, 0)
        self.assertEqual(len(payload["installed"]), 1, "a directory link must not be skipped")
        self.assertEqual(payload["installed"][0]["status"], "linked")

    def test_linked_parent_folder_before_the_root_is_not_inspected(self):
        real = self.outside / "agents-home"
        make_skill(real / "skills")
        make_link(real, self.home / ".agents")
        code, payload = self.payload()
        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "incomplete")
        self.assertEqual(payload["installed"], [])
        self.assertEqual(len(payload["linked_roots"]), 1)
        root = payload["root_states"][0]
        self.assertEqual(root["state"], "linked")
        self.assertIn(".agents", root["note"])
        self.assertIn("not followed or inspected", root["note"])
        code, text = self.run_check()
        self.assertNotIn("Install one", text)

    def test_nested_linked_folder_is_not_followed(self):
        directory = make_skill(self.folder / ".agents" / "skills")
        target = self.outside / "nested-source"
        target.mkdir()
        (target / "SKILL.md").write_text("---\nname: pc-diagnostics\n---\n", encoding="utf-8")
        make_link(target, directory / SKILL)
        code, payload = self.payload()
        self.assertEqual(code, 0)
        entry = payload["installed"][0]
        self.assertFalse(any("nested copy" in finding for finding in entry["findings"]))
        self.assertTrue(any("nested folder was not inspected" in note for note in entry["notes"]))

    def test_linked_license_is_reported_and_left_uninspected(self):
        directory = make_skill(self.folder / ".agents" / "skills", license_file=False)
        target = self.outside / "LICENSE"
        target.write_text("MIT\n", encoding="utf-8")
        make_link(target, directory / "LICENSE")
        code, payload = self.payload()
        self.assertEqual(code, 0)
        entry = payload["installed"][0]
        self.assertEqual(entry["status"], "linked")
        self.assertEqual(entry["findings"], [])
        self.assertTrue(any("LICENSE is a link" in note for note in entry["notes"]))

    def test_broken_license_link_is_a_problem(self):
        directory = make_skill(self.folder / ".agents" / "skills", license_file=False)
        target = self.outside / "LICENSE"
        target.write_text("MIT\n", encoding="utf-8")
        make_link(target, directory / "LICENSE")
        target.unlink()
        code, payload = self.payload()
        self.assertEqual(code, 1)
        findings = " ".join(payload["installed"][0]["findings"])
        self.assertIn("LICENSE is a broken link", findings)
        self.assertNotIn("missing license file", findings)

    def test_incomplete_copy_counts_as_a_scope_conflict(self):
        make_skill(self.home / ".agents" / "skills")
        make_skill(self.folder / ".agents" / "skills", skill_md=False)
        code, payload = self.payload()
        self.assertEqual(code, 1)
        self.assertEqual(len(payload["same_agent_conflicts"]), 1)
        self.assertEqual(payload["same_agent_conflicts"][0]["skill"], SKILL)

    def test_conflict_groups_by_agent_with_a_third_agent_reusing_the_skill(self):
        make_skill(self.home / ".agents" / "skills")
        make_skill(self.folder / ".agents" / "skills")
        make_skill(self.folder / ".claude" / "skills")
        code, payload = self.payload()
        self.assertEqual(code, 1)
        self.assertEqual(len(payload["same_agent_conflicts"]), 1)
        self.assertEqual(payload["same_agent_conflicts"][0]["skill"], SKILL)
        self.assertEqual(len(payload["cross_agent_reuse"]), 1)
        self.assertEqual(payload["cross_agent_reuse"][0]["skill"], SKILL)
        self.assertEqual({entry["agent"] for entry in payload["installed"]}, {"Codex", "Claude Code"})

    def test_linked_root_is_distinguished_from_an_absent_root(self):
        target = self.outside / "skills"
        make_skill(target)
        root = self.home / ".agents" / "skills"
        root.parent.mkdir(parents=True)
        make_link(target, root)
        code, payload = self.payload()
        states = {entry["root"]: entry["state"] for entry in payload["root_states"]}
        self.assertEqual(states[str(root)], "linked")
        self.assertEqual(states[str(self.folder / ".agents" / "skills")], "absent")
        self.assertEqual(payload["linked_roots"], [str(root)])
        self.assertEqual(payload["status"], "incomplete")

    def test_text_and_json_agree_on_status_and_counts(self):
        make_skill(self.folder / ".agents" / "skills", license_file=False)
        code, text = self.run_check()
        _, payload = self.payload()
        self.assertEqual(code, 1)
        self.assertEqual(payload["status"], "inspection-completed")
        self.assertIn(f"Inspection status: {payload['status']}", text)
        self.assertEqual(payload["problems"], 1)
        self.assertIn("1 released-skill folder(s) need attention, 0 have no reported problem", text)

    def test_partial_coverage_is_reported_when_a_skill_is_found_elsewhere(self):
        make_skill(self.folder / ".agents" / "skills")
        root = self.home / ".claude" / "skills"
        target = self.outside / "claude-skills"
        target.mkdir(parents=True)
        make_link(target, root)
        code, payload = self.payload()
        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "inspection-completed")
        self.assertEqual(payload["coverage"], "partial")
        self.assertEqual(payload["uninspected_roots"], [str(root)])
        _, text = self.run_check()
        self.assertIn("Inspection status: inspection-completed", text)
        self.assertIn("Coverage: partial. 1 of", text)
        self.assertIn("not confirmed absent", text)

    def test_invalid_paths_exit_with_usage_error(self):
        with self.assertRaises(SystemExit) as raised:
            with redirect_stdout(StringIO()):
                check_install.main(["--folder", str(self.folder / "absent"), "--home", str(self.home)])
        self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
