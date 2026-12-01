#!/usr/bin/env python3
"""Read-only inspection of locally installed Tech Support Skills.

Looks only in the documented skill directories for the current folder and the
current user's home. It never walks outside those roots, never changes anything
and never contacts the network. Exit status is 0 for a completed inspection with
no findings, 1 when an installed skill is incomplete or duplicated, and 2 for
invalid arguments.

Usage:
    python scripts/check-install.py
    python scripts/check-install.py --json
    python scripts/check-install.py --folder C:/Support --home C:/Users/me
"""

import argparse
import json
import os
import sys
from pathlib import Path

SKILLS = (
    "internet-diagnostics",
    "pc-diagnostics",
    "disk-cleanup",
    "game-diagnostic",
    "game-optimizer",
)
LICENSE_NAMES = ("LICENSE", "LICENSE.md", "LICENSE.txt")


def install_roots(folder: Path, home: Path):
    """Documented discovery locations, personal first. Never a drive-wide search."""
    return (
        ("Codex", "personal", home / ".agents" / "skills"),
        ("Codex", "project", folder / ".agents" / "skills"),
        ("Claude Code", "personal", home / ".claude" / "skills"),
        ("Claude Code", "project", folder / ".claude" / "skills"),
        ("OpenCode", "personal", home / ".config" / "opencode" / "skills"),
        ("OpenCode", "project", folder / ".opencode" / "skills"),
        ("Gemini CLI", "personal", home / ".gemini" / "skills"),
        ("Gemini CLI", "project", folder / ".gemini" / "skills"),
    )


def frontmatter_name(skill_md: Path):
    """Read the small `name:` field from the leading frontmatter block only."""
    try:
        with skill_md.open("r", encoding="utf-8", errors="replace") as handle:
            lines = [handle.readline() for _ in range(40)]
    except OSError:
        return None
    if not lines or lines[0].strip() != "---":
        return None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if line.startswith("name:"):
            return line.split(":", 1)[1].strip().strip("\"'") or None
    return None


def inspect_skill(directory: Path):
    """Inspect one candidate skill folder without following symlinks outward."""
    findings = []
    skill_md = directory / "SKILL.md"
    if not skill_md.is_file():
        findings.append("missing SKILL.md")
    else:
        declared = frontmatter_name(skill_md)
        if declared and declared != directory.name:
            findings.append(f"frontmatter name '{declared}' differs from folder '{directory.name}'")
    if not (directory / "references").is_dir():
        findings.append("missing references folder")
    if not any((directory / name).is_file() for name in LICENSE_NAMES):
        findings.append("missing license file")
    nested = directory / directory.name / "SKILL.md"
    if nested.is_file():
        findings.append(f"nested copy at {directory.name}/{directory.name}/SKILL.md")
    unexpected = sorted(
        entry.name for entry in os.scandir(directory)
        if entry.is_symlink() and entry.name not in {"SKILL.md", "references", "assets", "scripts"}
    )
    if unexpected:
        findings.append("symbolic links present: " + ", ".join(unexpected))
    return findings


def collect(folder: Path, home: Path):
    results = []
    visited = set()
    for agent, scope, root in install_roots(folder, home):
        try:
            if not root.is_dir():
                continue
            entries = sorted(os.scandir(root), key=lambda entry: entry.name)
        except OSError as error:
            results.append({
                "agent": agent, "scope": scope, "root": str(root), "skill": None,
                "status": "unreadable", "findings": [error.strerror or "unreadable directory"],
            })
            continue
        for entry in entries:
            if not entry.is_dir(follow_symlinks=False):
                continue
            resolved = Path(entry.path).resolve()
            if resolved in visited:
                continue
            visited.add(resolved)
            if entry.name not in SKILLS:
                # Other skills in the same folder are left alone; only a count is reported.
                results.append({
                    "agent": agent, "scope": scope, "root": str(root), "skill": entry.name,
                    "status": "other", "findings": [], "known": False,
                })
                continue
            findings = inspect_skill(Path(entry.path))
            results.append({
                "agent": agent, "scope": scope, "root": str(root), "skill": entry.name,
                "status": "complete" if not findings else "incomplete", "findings": findings,
                "known": True,
            })
    duplicates = {}
    for result in results:
        if result["skill"] and result["status"] == "complete":
            duplicates.setdefault(result["skill"], []).append(result)
    for skill, copies in duplicates.items():
        if len(copies) > 1:
            locations = "; ".join(f"{copy['agent']} {copy['scope']}" for copy in copies)
            for copy in copies:
                copy["findings"].append(f"duplicate copy also found in {locations}")
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description="Inspect installed Tech Support Skills without changing anything.")
    parser.add_argument("--folder", default=os.getcwd(), help="Agent workspace to inspect (project scope).")
    parser.add_argument("--home", default=str(Path.home()), help="Home folder to inspect (personal scope).")
    parser.add_argument("--json", action="store_true", help="Print JSON instead of text.")
    args = parser.parse_args(argv)
    folder, home = Path(args.folder), Path(args.home)
    if not folder.is_dir() or not home.is_dir():
        parser.error("--folder and --home must be existing directories")

    results = collect(folder, home)
    installed = [result for result in results if result["status"] in {"complete", "incomplete"}]
    other = [result for result in results if result["status"] == "other"]
    unreadable = [result for result in results if result["status"] == "unreadable"]
    problems = [result for result in installed + unreadable if result["findings"]]
    summary = {
        "checked_roots": [str(root) for _, _, root in install_roots(folder, home)],
        "known_skills": list(SKILLS),
        "installed": installed + unreadable,
        "other_skill_folders": len(other),
        "problems": len(problems),
        "none_found": not installed,
    }

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print("Checked these documented locations only:")
        for root in summary["checked_roots"]:
            print(f"  {root}")
        if not installed:
            print("\nNo skill folders found. Install one, then run this again from the folder you use with the agent.")
        for result in installed:
            label = result["skill"] or "(unreadable)"
            known = "" if result.get("known", True) else " [not a released skill]"
            print(f"\n{result['agent']} {result['scope']}: {label}{known}")
            if result["findings"]:
                for finding in result["findings"]:
                    print(f"  - {finding}")
            else:
                print("  complete: SKILL.md, references and licence present")
        if other:
            print(f"\n{len(other)} other skill folder(s) are present in these locations and were not checked.")
        print(f"\n{len(problems)} released-skill folder(s) need attention, {len(installed) - len(problems)} look complete.")
        print("This is a file check, not proof that an agent has loaded a skill. Ask the agent which skills it can see.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
