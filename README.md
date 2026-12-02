# Tech Support Skills

Open-source Agent Skills for PC troubleshooting in Codex, Claude Code and other compatible agents.
Investigate Wi-Fi drops, frozen calls, game stutter or low disk space on Windows, macOS and Linux. Start with read-only
checks, compare evidence and ask the agent for an offline report.

See a [fictional diagnostics report](skills/internet-diagnostics/assets/report-example.md) or
[browse the Skills.sh listing](https://skills.sh/jvickusa/tech-support-skills).

## Pick your problem

| What is happening | Skill | Manual route, if you would rather not use an agent |
| --- | --- | --- |
| Websites, calls or streams stall while a speed test looks fine | [internet-diagnostics](skills/internet-diagnostics/SKILL.md) | [Connection checks](https://whyismyinternetcrap.com/guides/connection-checks) |
| The whole Windows PC feels slow, even with quiet Task Manager graphs | [pc-diagnostics](skills/pc-diagnostics/SKILL.md) | [Slow Windows PC](https://whyismyinternetcrap.com/guides/slow-windows-pc) |
| A drive is full, or an update will not fit | [disk-cleanup](skills/disk-cleanup/SKILL.md) | [Free disk space](https://whyismyinternetcrap.com/guides/free-disk-space-windows) |
| A game stutters, runs slowly, lags or crashes | [game-diagnostic](skills/game-diagnostic/SKILL.md) | [Frame pacing at high FPS](https://whyismyinternetcrap.com/guides/game-stutter-high-fps) |
| You have a baseline and want to test one change | [game-optimizer](skills/game-optimizer/SKILL.md) | [Capture a benchmark](https://whyismyinternetcrap.com/guides/capture-gaming-benchmark) |

Already have an agent? Install one skill below and confirm the agent can see it.
No agent, or a PC that will not start? Use the manual route; every link above works without an installation.
Read [Before your first check](docs/onboarding.md) for the contract shared by all five skills.

## Installation

With [Node.js](https://nodejs.org/) (including npm/npx) and [Git](https://git-scm.com/) installed, run:

```sh
npx skills add jvickusa/tech-support-skills
```

The [Skills CLI](https://github.com/vercel-labs/skills) discovers all five skills and installs your selection
for your selected agent. Follow any selection and confirmation prompts. Supported agents include Codex
and Claude Code. By default, installation is scoped to the current project folder.

Add `--list` to list the available skills without writing one into an agent folder. `npx` still downloads
and runs the installer package, so the download itself is not passive. Review the skill and its bundled scripts
before granting an agent shell access. The CLI supports opting out of its aggregate install telemetry
with `DISABLE_TELEMETRY=1`. See the [Skills CLI documentation](https://www.skills.sh/docs/cli).

To make it available across your projects:

```sh
npx skills add jvickusa/tech-support-skills --global
```

To select this skill and specific agents explicitly:

```sh
npx skills add jvickusa/tech-support-skills --skill internet-diagnostics --agent codex claude-code
```

Replace `internet-diagnostics` with `game-diagnostic`, `game-optimizer`, `disk-cleanup` or `pc-diagnostics` to select another skill.

No Node.js or Git? Use [manual installation](docs/installation.md).
**Python is not required for guided troubleshooting.** The agent can use commands already available
on Windows, macOS, or Linux. The optional Python collector batches those checks into a report.

## Use

Open your agent in the folder where you installed the skill and ask:

> Use internet-diagnostics. My game lags when someone uploads, but my speed test looks good.
> I'm not technical—explain each test and guide me one step at a time.

You can also invoke `$internet-diagnostics` in Codex or `/internet-diagnostics` in Claude Code.
Refresh or restart your agent if the skill does not appear.

The agent asks about your symptoms, selects checks for your operating system, compares results,
and writes a troubleshooting report. It distinguishes observed problems from possible causes,
including what remains unknown. You do not need coding experience to follow its guidance.

Ask for **Markdown**, **HTML**, or **both**. Reports use adaptable templates; the agent chooses content
based on your investigation. The HTML report matches the site's visual style and opens offline directly
in a browser, without Python, Node.js or a server. Use the browser's Print / Save as PDF if needed.
See [fictional Markdown preview](skills/internet-diagnostics/assets/report-example.md) or download and open
the [standalone HTML preview](skills/internet-diagnostics/assets/report-example.html).

## Before the first check

Every skill follows the same contract, explained in [Before your first check](docs/onboarding.md):
confirm the affected computer, say whether output can reach a hosted model, run one read-only check at a
time, ask before each one, treat a report file or a settings change as a separate approval, and report
unavailable readings as unavailable. A skill shapes instructions; it is not a sandbox, a model or a
replacement for your own judgment. The website's [AI-assisted support guides](https://whyismyinternetcrap.com/pc-help)
cover the same ground for readers who have not chosen an agent yet.

## Available skills

| Skill | Use it for |
| --- | --- |
| [internet-diagnostics](skills/internet-diagnostics/SKILL.md) | Wi-Fi, DNS, VPN, congestion, buffering, calls and connection problems |
| [game-diagnostic](skills/game-diagnostic/SKILL.md) | Low FPS, stutter, input delay, rubber-banding, crashes and loading stalls; read-only evidence first |
| [game-optimizer](skills/game-optimizer/SKILL.md) | One authorized, reversible, evidence-backed experiment at a time; matched benchmarks and rollback decisions |
| [disk-cleanup](skills/disk-cleanup/SKILL.md) | Low storage on Windows, macOS and Linux, guided cleanup review, and same-volume free-space comparison |
| [pc-diagnostics](skills/pc-diagnostics/SKILL.md) | Windows 11 slowdowns, startup timing, hangs, crashes and restart timelines with optional local PowerShell capture |

Gaming skills support Windows, macOS and Linux, require no Python for guided use, and include their own
workflow references and offline report templates. Optional capture tools are not installed automatically.

If you already have a verified frame-interval sequence, game-diagnostic includes an optional
[offline Python analyzer](skills/game-diagnostic/references/frame-analysis.md).

> Use game-diagnostic. My game starts stuttering after ten minutes. Start read-only, help me reproduce it,
> and compare frame timing with relevant CPU, GPU, memory, storage and power evidence.

> Use game-optimizer with my diagnostic findings. Help me improve frame pacing while preserving image quality.
> Prepare one experiment with its baseline, side effects and rollback, then ask before changing settings.

Invoke `$game-diagnostic` or `$game-optimizer` in Codex, or the corresponding slash command in Claude Code.
The optimizer establishes a baseline when no diagnostic report exists; it does not require another installed skill.

> Use disk-cleanup. My update ran out of space. Identify the affected volume and start read-only.
> Show me one supported cleanup option and ask before any changes.

Invoke `$disk-cleanup` in Codex or `/disk-cleanup` in Claude Code. Guided native inspection requires no
Python. The optional metadata scanner is for supported local Linux filesystems. See the
[fictional report](skills/disk-cleanup/assets/report-example.md).
For manual cleanup steps, see the [Windows](https://whyismyinternetcrap.com/guides/free-disk-space-windows), [macOS](https://whyismyinternetcrap.com/guides/free-disk-space-macos), or [GNU/Linux](https://whyismyinternetcrap.com/guides/free-disk-space-linux) guide.

> Use pc-diagnostics. My Windows 11 desktop slows down even when CPU looks quiet. Help me time one local task and decide what to watch in Task Manager. Keep the checks read-only.

Invoke `$pc-diagnostics` in Codex or `/pc-diagnostics` in Claude Code. Use Task Manager alone or preview
the optional [local sampler](skills/pc-diagnostics/references/collection.md). Use the
[offline Markdown template](skills/pc-diagnostics/assets/report.md) for a reviewed summary.
For a restart, crash or startup delay, use the [Windows incident workflow](skills/pc-diagnostics/references/incidents.md) and [timeline worksheet](skills/pc-diagnostics/assets/incident-worksheet.md).

## What internet-diagnostics covers

The first skill investigates local connections, Wi-Fi, name resolution (DNS), delay under load,
VPNs, routing, and problems affecting one application. It supports Windows, macOS, and Linux.

For video calls, it also guides WebRTC/TURN relay troubleshooting. Its optional local browser probe
checks whether a relay can be allocated; call quality and loss require actual application statistics.
See the [skill workflow](skills/internet-diagnostics/SKILL.md) or [optional diagnostic tools](docs/tools.md)
for details. Gaming skills distinguish game rendering/resource constraints from network symptoms.

For a guided browser check, use [Why Is My Internet Crap?](https://whyismyinternetcrap.com/check).
The [PC Help handoff](https://whyismyinternetcrap.com/pc-help) shows which readings to copy into your agent
and what to leave private. For a brief Windows interruption, start with the
[timestamp worksheet](https://whyismyinternetcrap.com/guides/windows-internet-drops).
The [isolated upload study](https://whyismyinternetcrap.com/stories/latency-under-upload) shows why
comparing idle, upload and recovery can help. Site results are shared with the agent only when you copy them.

## Safety and privacy

Checks are read-only by default. The agent explains commands and requires explicit approval before
changing network settings, disconnecting a VPN, or taking other disruptive actions.

Diagnostic logs stay local unless you choose to share them. They can contain network names and addresses;
review and redact them first. Never provide passwords, long-term API keys, or VPN credentials.
The optional TURN probe uses temporary credentials entered directly in its local form.
The skill adds no telemetry or automatic diagnostic uploads. Your agent and the third-party installer
have their own data policies.

## Development

To work on the repository, clone it and run the existing tests:

```sh
git clone https://github.com/jvickusa/tech-support-skills.git
cd tech-support-skills
python -m unittest discover -s tests -v
node --test tests/turn-probe.test.mjs
```

Development tests require Python 3.10+ and Node.js 22+. CI runs on Windows, macOS, and Linux.
See [validation and live-test limits](docs/validation.md).

### Evaluation harness

The offline replay suite in [`evals/`](evals/README.md) pins nine documented acceptance
scenarios as 28 deterministic trajectories: an oracle report per case, a capability and
approval policy, time-released evidence, and intentionally incorrect trajectories that must
fail for the declared reason. It needs no provider, runs no model and makes no claim about
model quality.

```sh
python evals/run-replay.py --all
```

R17, R19 and R20 experiment protocols are prepared in [`evals/experiments/`](evals/experiments/README.md)
and have not been executed. They need their own authorization and budget.
Skills follow the open [Agent Skills specification](https://agentskills.io/specification), with references
and scripts bundled inside each skill. The installer downloads these skill folders directly from GitHub.

## License

[MIT](LICENSE). Each installable skill includes its license.
Report fonts use the SIL Open Font License; notices are bundled and embedded in the standalone HTML.
