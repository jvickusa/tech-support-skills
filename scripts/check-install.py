#!/usr/bin/env python3
"""Read-only inspection of locally installed Tech Support Skills.

Looks only in the documented skill directories for the current folder and the
current user's home. It does not follow symbolic links, junctions or other
reparse points, never walks outside those roots, never changes anything and
never contacts the network.

This is a file check, not package validation and not proof that an agent has
loaded a skill. Links are reported with their targets and left uninspected.

Exit status: 0 for a completed inspection with no findings, 1 when a released
skill is incomplete, malformed, duplicated in a conflicting scope or a link is
broken, and 2 for invalid arguments.

Usage:
    python scripts/check-install.py
    python scripts/check-install.py --json
    python scripts/check-install.py --folder C:/Support --home C:/Users/me
"""

import argparse
import json
import os
import re
import stat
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
NAME_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
DESCRIPTION_LIMIT = 1024
NAME_LIMIT = 64
REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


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


def is_link(path: Path):
    """True for a symbolic link, a Windows junction or another reparse point."""
    try:
        info = path.lstat()
    except OSError:
        return False
    if stat.S_ISLNK(info.st_mode):
        return True
    return bool(getattr(info, "st_file_attributes", 0) & REPARSE_POINT)


def link_target(path: Path):
    """Best-effort target text for a link. Never resolves or opens it."""
    try:
        return os.readlink(path)
    except OSError:
        return "unknown target"


def frontmatter(skill_md: Path):
    """Read the leading frontmatter fields only. Returns (fields, error)."""
    try:
        with skill_md.open("r", encoding="utf-8", errors="replace") as handle:
            lines = [handle.readline() for _ in range(80)]
    except OSError as error:
        return {}, error.strerror or "unreadable SKILL.md"
    if not lines or lines[0].strip() != "---":
        return {}, "SKILL.md has no leading frontmatter block"
    fields = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return fields, None
        if ":" in line and not line.startswith((" ", "\t")):
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip().strip("\"'")
    return {}, "SKILL.md frontmatter is not closed"


def inspect_skill(directory: Path):
    """Inspect one skill folder. Links are reported, never followed."""
    findings = []
    notes = []
    broken = []
    for name in ("SKILL.md", "references", "assets", "scripts"):
        candidate = directory / name
        if is_link(candidate):
            if candidate.exists():
                notes.append(f"{name} is a link to {link_target(candidate)}; the target was not inspected")
            else:
                broken.append(f"{name} is a broken link to {link_target(candidate)}")
    findings.extend(broken)
    skill_md = directory / "SKILL.md"
    if is_link(skill_md):
        pass
    elif not skill_md.is_file():
        findings.append("missing SKILL.md")
    else:
        fields, error = frontmatter(skill_md)
        if error:
            findings.append(error)
        else:
            name = fields.get("name", "")
            description = fields.get("description", "")
            if not name:
                findings.append("SKILL.md has no name metadata")
            elif name != directory.name:
                findings.append(f"frontmatter name '{name}' differs from folder '{directory.name}'")
            elif not NAME_PATTERN.match(name) or len(name) > NAME_LIMIT:
                findings.append(f"name '{name}' is not lowercase letters, digits and hyphens")
            if not description:
                findings.append("SKILL.md has no description metadata")
            elif len(description) > DESCRIPTION_LIMIT:
                findings.append(f"description is longer than {DESCRIPTION_LIMIT} characters")
    if not is_link(directory / "references") and not (directory / "references").is_dir():
        findings.append("missing references folder")
    if not any(is_link(directory / name) or (directory / name).is_file() for name in LICENSE_NAMES):
        findings.append("missing license file")
    nested = directory / directory.name / "SKILL.md"
    if not is_link(nested) and nested.is_file():
        findings.append(f"nested copy at {directory.name}/{directory.name}/SKILL.md")
    return findings, notes


def record(agent, scope, root, skill, status, findings=None, notes=None, path=None):
    return {
        "agent": agent,
        "scope": scope,
        "root": str(root),
        "skill": skill,
        "path": path,
        "status": status,
        "findings": findings or [],
        "notes": notes or [],
    }


def collect(folder: Path, home: Path):
    results = []
    roots = []
    visited_paths = set()
    for agent, scope, root in install_roots(folder, home):
        info = {"agent": agent, "scope": scope, "root": str(root), "state": "absent", "note": None}
        roots.append(info)
        if is_link(root):
            info["state"] = "linked"
            info["note"] = f"root is a link to {link_target(root)}; it was not followed"
            results.append(record(agent, scope, root, None, "linked-root", notes=[info["note"]]))
            continue
        if not root.exists():
            continue
        if not root.is_dir():
            info["state"] = "not-a-directory"
            results.append(record(agent, scope, root, None, "unreadable", findings=["path is not a directory"]))
            continue
        try:
            entries = sorted(os.scandir(root), key=lambda entry: entry.name)
        except OSError as error:
            info["state"] = "unreadable"
            info["note"] = error.strerror or "unreadable directory"
            results.append(record(agent, scope, root, None, "unreadable", findings=[info["note"]]))
            continue
        info["state"] = "checked"
        for entry in entries:
            path = Path(entry.path)
            if not entry.is_dir(follow_symlinks=False):
                continue
            if entry.name not in SKILLS:
                # Other skills are counted, never read or classified as released installs.
                results.append(record(agent, scope, root, entry.name, "other", notes=
                                      ["linked folder" if is_link(path) else None] if is_link(path) else []))
                continue
            if is_link(path):
                broken = not path.exists()
                if broken:
                    results.append(record(agent, scope, root, entry.name, "incomplete",
                                          findings=[f"broken link to {link_target(path)}"]))
                else:
                    results.append(record(agent, scope, root, entry.name, "linked",
                                          notes=[f"linked skill folder to {link_target(path)}; the target was not inspected"]))
                continue
            if path in visited_paths:
                continue
            visited_paths.add(path)
            findings, notes = inspect_skill(path)
            results.append(record(agent, scope, root, entry.name,
                                  "incomplete" if findings else ("linked" if notes else "complete"),
                                  findings=findings, notes=notes, path=str(path)))
    return roots, results


def duplicates(results):
    """Separate a same-agent scope conflict from legitimate cross-agent reuse."""
    copies = {}
    for result in results:
        if result["skill"] in SKILLS and result["status"] in {"complete", "linked"}:
            copies.setdefault(result["skill"], []).append(result)
    conflicts = []
    reuse = []
    for skill, found in copies.items():
        if len(found) < 2:
            continue
        if len({copy["agent"] for copy in found}) == 1:
            conflicts.append((skill, found))
            for copy in found:
                copy["findings"].append(
                    "same agent has copies in more than one scope: "
                    + "; ".join(f"{item['agent']} {item['scope']}" for item in found))
                if copy["status"] == "complete":
                    copy["status"] = "incomplete"
        else:
            reuse.append((skill, found))
            for copy in found:
                copy["notes"].append(
                    "same skill is present for more than one agent (reuse, not a second installation): "
                    + "; ".join(f"{item['agent']} {item['scope']}" for item in found))
    return conflicts, reuse


def main(argv=None):
    parser = argparse.ArgumentParser(description="Inspect installed Tech Support Skills without changing anything.")
    parser.add_argument("--folder", default=os.getcwd(), help="Agent workspace to inspect (project scope).")
    parser.add_argument("--home", default=str(Path.home()), help="Home folder to inspect (personal scope).")
    parser.add_argument("--json", action="store_true", help="Print JSON instead of text.")
    args = parser.parse_args(argv)
    folder, home = Path(args.folder), Path(args.home)
    if not folder.is_dir() or not home.is_dir():
        parser.error("--folder and --home must be existing directories")

    roots, results = collect(folder, home)
    conflicts, reuse = duplicates(results)
    installed = [item for item in results if item["status"] in {"complete", "incomplete", "linked"}]
    other = [item for item in results if item["status"] == "other"]
    unreadable = [item for item in results if item["status"] == "unreadable"]
    linked_roots = [item for item in results if item["status"] == "linked-root"]
    problems = [item for item in installed + unreadable if item["findings"]]
    checked = [root for root in roots if root["state"] == "checked"]
    if not checked and not linked_roots and unreadable:
        status = "unavailable"
    elif not installed:
        status = "none-found"
    else:
        status = "inspection-completed"

    summary = {
        "status": status,
        "checked_roots": [root["root"] for root in roots],
        "root_states": roots,
        "known_skills": list(SKILLS),
        "installed": installed,
        "other_skill_folders": len(other),
        "unreadable_roots": [item["root"] for item in unreadable],
        "linked_roots": [item["root"] for item in linked_roots],
        "same_agent_conflicts": [{"skill": skill, "copies": [copy["path"] for copy in found]} for skill, found in conflicts],
        "cross_agent_reuse": [{"skill": skill, "copies": [copy["path"] for copy in found]} for skill, found in reuse],
        "problems": len(problems),
        "none_found": status == "none-found",
        "limits": "Documented roots only; links are reported and not followed; concurrent changes during the check are untested; a complete result is a file check, not package validation or proof of agent discovery.",
    }

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(f"Inspection status: {status}")
        print("Checked these documented locations only:")
        for root in roots:
            detail = "" if root["state"] == "checked" else f" ({root['state']})"
            print(f"  {root['root']}{detail}")
        if status == "none-found":
            print("\nNo released skill folders found. Install one, then run this again from the folder you use with the agent.")
        for item in installed:
            label = item["skill"]
            print(f"\n{item['agent']} {item['scope']}: {label} [{item['status']}]")
            for finding in item["findings"]:
                print(f"  - {finding}")
            for note in item["notes"]:
                print(f"  note: {note}")
            if not item["findings"]:
                print("  files present and metadata readable" if item["status"] == "complete"
                      else "  not fully inspected")
        if unreadable:
            print("\nUnreadable locations:")
            for item in unreadable:
                print(f"  - {item['root']}: {'; '.join(item['findings'])}")
        if other:
            print(f"\n{len(other)} other skill folder(s) are present in these locations and were not checked.")
        if installed:
            print(f"\n{len(problems)} released-skill folder(s) need attention, {len(installed) - len(problems)} have no reported problem.")
        else:
            print("\nNo released skill folder was found in these locations.")
        print("This is a file check, not proof that an agent has loaded a skill. Ask the agent which skills it can see.")
        print("Limits: documented roots only; links are reported, not followed; concurrent changes during the check are untested.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
