# Manual installation and maintenance

Use this option if you do not have Node.js/npx, prefer to copy the skill yourself, or already have a skill installed and need to check or update it.

Download the repository with GitHub's **Code → Download ZIP**, then extract it (do not copy from the preview inside the ZIP window).
Or, if Git is installed:

```sh
git clone https://github.com/jvickusa/tech-support-skills.git
```

Choose `internet-diagnostics`, `pc-diagnostics`, `disk-cleanup`, `game-diagnostic` or `game-optimizer`. Copy the **whole** corresponding folder
under `skills/`, including `SKILL.md`, references, assets, license and any scripts. Each skill installs independently.
Review any existing installation before replacing it.

| Agent | Personal destination | Project destination |
| --- | --- | --- |
| Codex | `~/.agents/skills/internet-diagnostics/` | `.agents/skills/internet-diagnostics/` |
| Claude Code | `~/.claude/skills/internet-diagnostics/` | `.claude/skills/internet-diagnostics/` |
| OpenCode | `~/.config/opencode/skills/internet-diagnostics/` | `.opencode/skills/internet-diagnostics/` |
| Gemini CLI | `~/.gemini/skills/internet-diagnostics/` | `.gemini/skills/internet-diagnostics/` |
| Other compatible agents | Agent's documented skills directory | Agent's documented skills directory |

`~` means your home folder. Personal installations work across projects; project installations work in that folder.
Replace `internet-diagnostics` in destination paths and examples with the chosen skill name.

From the extracted repository, macOS/Linux personal Codex installation:

```sh
mkdir -p ~/.agents/skills
cp -R skills/internet-diagnostics ~/.agents/skills/
```

Windows PowerShell personal Codex installation:

```powershell
New-Item -ItemType Directory -Force "$HOME/.agents/skills" | Out-Null
Copy-Item -Recurse skills/internet-diagnostics "$HOME/.agents/skills/"
```

For Claude Code replace `.agents` with `.claude`. You can also copy folders using your file manager; on Windows, hidden folders may need **View → Show → Hidden items**.
Refresh or restart the agent afterwards, then follow [the usage example](../README.md#use).

See [Codex discovery documentation](https://developers.openai.com/codex/skills),
[Claude Code skills documentation](https://code.claude.com/docs/en/skills),
[OpenCode skills documentation](https://opencode.ai/docs/skills/) and
[Gemini CLI skills documentation](https://geminicli.com/docs/cli/skills/) for agent-specific details.

## Verify and maintain

Installing a folder is not proof that the agent loaded it. Confirm both:

1. **Ask the agent.** "Which skills can you see, and what path did this one load from?" Then ask it to summarise the skill's read-only and approval rules without running anything. Codex's CLI also accepts `$internet-diagnostics`, Claude Code uses `/internet-diagnostics`, and Gemini CLI lists skills with `/skills`.
2. **Look at the files.** `SKILL.md` must sit directly inside the skill folder, not one level deeper. The scope must match where the agent starts: a personal install is not visible from a project that reads project scope.

From a clone, the optional checker inspects only the documented locations above for the current folder and the current user:

```sh
python scripts/check-install.py
python scripts/check-install.py --json --folder C:/Support --home C:/Users/me
```

It reports missing or malformed required metadata (a `name` matching the folder, a `description`), a missing references folder, a missing licence, nested copies, and same-agent copies in two scopes. A skill present for two different agents is reported as reuse rather than an error, because the compatibility folders are legitimate.

It never follows a symbolic link, junction or reparse point, including a linked folder in the path above a discovery root. A linked root, a linked skill folder, a linked file inside a skill and a broken link are each reported with their target and left uninspected, so a link is never counted as a clean install and its contents and validity stay unknown. A linked location is reported as incomplete rather than absent: the checker will not tell you to install a skill merely because an existing installation was not inspected. Unreadable locations are reported instead of being skipped. The summary keeps the overall inspection status and adds a separate coverage value: `complete` when every documented location was inspected, and `partial` when any documented location was linked, not a directory or unreadable. The JSON output reports the same coverage in `coverage`, with the specific paths in `uninspected_roots`. A skill found in one scope therefore does not imply that the other scopes were read, and the text output says so before the per-location list. Copies that are incomplete still count when the same agent has the skill in two scopes, while a copy shared by two different agents is reported as reuse, not a conflict. It does not search the drive, contact the network or change anything. Exit status is 0 for a completed check with no findings, 1 when a folder needs attention or every documented location is unreadable, and 2 for invalid arguments.

The limits matter: it checks documented locations only, it inspects files rather than validating the whole package, it is not a complete discovery engine or a security boundary against concurrent filesystem changes, and it cannot prove that an agent loaded a skill. A file that changes between the inspection and the agent reading it is outside what this check can see. Python is optional and is used only for this check.

### Update one skill

- **Agent app:** updates itself. Menus, permission defaults and discovery can change, so re-verify afterwards.
- **Skill:** changes only when you replace it. Update the one skill you use, and read its release note or diff first.
- **Model:** can change without either of the above and can change how the same skill behaves.

For a manual install: quit the agent, move the current folder out of the discovery path as a backup, copy in the reviewed replacement, reopen the agent, and confirm the skill is discovered. Keep the backup until the new copy works, then delete it.

For a CLI-managed install, check the installer's current documentation for its update and removal options and confirm the scope. Do not use unattended flags or accept an install-all prompt.

### Remove one skill

Delete that one skill folder. This should not affect other skills, the agent installation or the reports you saved elsewhere. Keep the reports: they are the part you cannot download again.

## When the skill does not appear

| Symptom | Likely cause | Check |
| --- | --- | --- |
| Agent lists nothing new | Not restarted, or wrong scope | Quit and reopen; compare personal versus project destination |
| Folder exists but is not discovered | Nested one level too deep | Flatten so `SKILL.md` sits directly in the skill folder |
| Works in one folder, not another | Project-scoped install, different working folder | Install to personal scope, or open the original folder |
| Two versions behave differently | Duplicate in personal and project scope | Remove one; compare the path the agent reports |
| Paths look wrong | Agent running in WSL or a container | Confirm whether it sees the Linux home or the Windows profile |
| Named skill ignored | The request did not name it, or it was not activated | Name the skill explicitly and ask which one it used |
| Installer finishes but nothing works | Missing Node.js/Git, network restriction, blocked policy | Use this manual route; never disable protections to install a skill |

If the cause is unclear, stop and use the manual guide for the symptom. A missing skill is an installation problem, not evidence about the computer.

## What installation does not decide

A skill folder decides instructions. The agent's sandbox and permission rules decide what can run. The model provider decides what happens to text. Your evidence decides what you can conclude. Read [Before your first check](onboarding.md) for the contract shared by all five skills.
