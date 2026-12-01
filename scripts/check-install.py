#!/usr/bin/env python3
"""Read-only inspection of locally installed Tech Support Skills.

Looks only in the documented skill directories for the current folder and the
current user's home. It does not follow symbolic links, junctions or other
reparse points, including linked folders above a discovery root. It never
walks outside those roots, never changes anything and never contacts the
network.

This is a bounded, best-effort file check, not package validation, a complete
discovery engine, a security boundary against concurrent filesystem changes
or proof that an agent has loaded a skill. Links are reported with their
targets and left uninspected, so a link's content and validity are unknown.

Exit status: 0 for a completed inspection with no findings, 1 when a released
skill is incomplete, malformed or duplicated in a conflicting scope, or a link
is broken, and 2 for invalid arguments.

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
UNINSPECTED_STATES = ("linked", "not-a-directory", "unreadable")
NAME_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
DESCRIPTION_LIMIT = 1024
NAME_LIMIT = 64
REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def install_roots(folder: Path, home: Path):
    """Documented discovery locations and their trust boundary, personal first."""
    return (
        ("Codex", "personal", home / ".agents" / "skills", home),
        ("Codex", "project", folder / ".agents" / "skills", folder),
        ("Claude Code", "personal", home / ".claude" / "skills", home),
        ("Claude Code", "project", folder / ".claude" / "skills", folder),
        ("OpenCode", "personal", home / ".config" / "opencode" / "skills", home),
        ("OpenCode", "project", folder / ".opencode" / "skills", folder),
        ("Gemini CLI", "personal", home / ".gemini" / "skills", home),
        ("Gemini CLI", "project", folder / ".gemini" / "skills", folder),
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


def linked_component(path: Path, base: Path):
    """First link between base (exclusive) and path (inclusive), or None.

    The base is the boundary supplied by the caller. Checking every component
    below it prevents the inspection from walking through a linked parent
    folder and then reporting the documented location as checked.
    """
    try:
        parts = path.relative_to(base).parts
    except ValueError:
        return path
    current = base
    for part in parts:
        current = current / part
        if is_link(current):
            return current
    return None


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

    for name in ("SKILL.md", "references", "assets", "scripts"):
        candidate = directory / name
        if not is_link(candidate):
            continue
        if candidate.exists():
            notes.append(f"{name} is a link to {link_target(candidate)}; the target was not inspected")
        else:
            findings.append(f"{name} is a broken link to {link_target(candidate)}")

    skill_md = directory / "SKILL.md"
    if not is_link(skill_md):
        if not skill_md.is_file():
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

    references = directory / "references"
    if not is_link(references) and not references.is_dir():
        findings.append("missing references folder")

    license_present = False
    license_broken = False
    for name in LICENSE_NAMES:
        candidate = directory / name
        if is_link(candidate):
            if candidate.exists():
                notes.append(f"{name} is a link to {link_target(candidate)}; the target was not inspected")
                license_present = True
            else:
                findings.append(f"{name} is a broken link to {link_target(candidate)}")
                license_broken = True
        elif candidate.is_file():
            license_present = True
    if not license_present and not license_broken:
        findings.append("missing license file")

    nested_dir = directory / directory.name
    nested = nested_dir / "SKILL.md"
    if is_link(nested_dir):
        notes.append(f"{directory.name} is a link to {link_target(nested_dir)}; the nested folder was not inspected")
    elif is_link(nested):
        if nested.exists():
            notes.append(f"nested SKILL.md is a link to {link_target(nested)}; the target was not inspected")
        else:
            findings.append(f"nested SKILL.md is a broken link to {link_target(nested)}")
    elif nested.is_file():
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
    for agent, scope, root, base in install_roots(folder, home):
        info = {"agent": agent, "scope": scope, "root": str(root), "state": "absent", "note": None}
        roots.append(info)
        linked = linked_component(root, base)
        if linked is not None:
            try:
                shown = linked.relative_to(base)
            except ValueError:
                shown = linked
            info["state"] = "linked"
            info["note"] = (
                f"{shown} is a link to {link_target(linked)}; "
                "the documented location was not followed or inspected"
            )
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
            link = is_link(path)
            if link:
                if entry.name in SKILLS:
                    if path.exists():
                        results.append(record(
                            agent, scope, root, entry.name, "linked",
                            notes=[f"linked skill folder to {link_target(path)}; the target was not inspected"],
                        ))
                    else:
                        results.append(record(
                            agent, scope, root, entry.name, "incomplete",
                            findings=[f"broken link to {link_target(path)}"],
                        ))
                else:
                    # Other skills are counted, never read or classified as released installs.
                    results.append(record(
                        agent, scope, root, entry.name, "other",
                        notes=[f"linked folder to {link_target(path)}; the target was not inspected"],
                    ))
                continue
            if not entry.is_dir():
                continue
            if entry.name not in SKILLS:
                results.append(record(agent, scope, root, entry.name, "other"))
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
    """Report same-agent scope conflicts and cross-agent reuse independently."""
    installed = [result for result in results
                 if result["skill"] in SKILLS and result["status"] in {"complete", "incomplete", "linked"}]

    groups = {}
    for result in installed:
        groups.setdefault((result["agent"], result["skill"]), []).append(result)
    conflicts = []
    for (agent, skill), found in groups.items():
        if len(found) < 2:
            continue
        conflicts.append((skill, found))
        where = "; ".join(f"{agent} {copy['scope']}" for copy in found)
        for copy in found:
            copy["findings"].append(f"same agent has copies in more than one scope: {where}")
            if copy["status"] == "complete":
                copy["status"] = "incomplete"

    by_skill = {}
    for result in installed:
        by_skill.setdefault(result["skill"], []).append(result)
    reuse = []
    for skill, found in by_skill.items():
        if len({copy["agent"] for copy in found}) < 2:
            continue
        reuse.append((skill, found))
        where = "; ".join(f"{copy['agent']} {copy['scope']}" for copy in found)
        for copy in found:
            copy["notes"].append(
                "same skill is present for more than one agent (reuse, not a second installation): " + where)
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
    needing_attention = [item for item in installed if item["findings"]]
    problems = len(needing_attention)
    checked = [root for root in roots if root["state"] == "checked"]
    uninspected = [root["root"] for root in roots if root["state"] in UNINSPECTED_STATES]
    coverage = "partial" if uninspected else "complete"
    if installed:
        status = "inspection-completed"
    elif not checked:
        if unreadable:
            status = "unavailable"
        elif linked_roots:
            status = "incomplete"
        else:
            status = "none-found"
    elif linked_roots or unreadable:
        status = "incomplete"
    else:
        status = "none-found"

    summary = {
        "status": status,
        "coverage": coverage,
        "uninspected_roots": uninspected,
        "checked_roots": [root["root"] for root in roots],
        "root_states": roots,
        "known_skills": list(SKILLS),
        "installed": installed,
        "other_skill_folders": len(other),
        "unreadable_roots": [item["root"] for item in unreadable],
        "linked_roots": [item["root"] for item in linked_roots],
        "same_agent_conflicts": [{"skill": skill, "copies": [copy["path"] for copy in found]} for skill, found in conflicts],
        "cross_agent_reuse": [{"skill": skill, "copies": [copy["path"] for copy in found]} for skill, found in reuse],
        "problems": problems,
        "none_found": status == "none-found",
        "limits": (
            "Documented roots only; links and linked parent folders are reported and not followed; "
            "concurrent changes during the check are untested; a complete result is a bounded file check, "
            "not package validation, a complete discovery engine or proof of agent discovery."
        ),
    }

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(f"Inspection status: {status}")
        if coverage == "partial":
            print(f"Coverage: partial. {len(uninspected)} of {len(roots)} documented location(s) were not "
                  "inspected, so a skill missing there is not confirmed absent.")
        else:
            print("Coverage: complete for the documented locations listed below.")
        print("Checked these documented locations only:")
        for root in roots:
            detail = "" if root["state"] == "checked" else f" ({root['state']})"
            print(f"  {root['root']}{detail}")
            if root["note"]:
                print(f"    note: {root['note']}")
        if status == "none-found":
            print("\nNo released skill folders found. Install one, then run this again from the folder you use with the agent.")
        elif status == "incomplete":
            print("\nThis inspection is incomplete: some documented locations are links, unreadable or not "
                  "directories. An absent skill is not confirmed, so check those locations before installing anything.")
        elif status == "unavailable":
            print("\nNo documented location could be inspected. Correct the locations listed above and run this again.")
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
            print(f"\n{problems} released-skill folder(s) need attention, "
                  f"{len(installed) - problems} have no reported problem.")
        elif status == "none-found":
            print("\nNo released skill folder was found in these locations.")
        print("This is a file check, not proof that an agent has loaded a skill. Ask the agent which skills it can see.")
        print("Limits: documented roots only; links and linked parent folders are reported, not followed; "
              "concurrent changes during the check are untested.")
    return 1 if problems or unreadable else 0


if __name__ == "__main__":
    sys.exit(main())
