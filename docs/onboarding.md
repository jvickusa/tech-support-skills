# Before your first check

This is the contract all five skills share when a person asks an agent for help with their own computer. Each skill still carries its own limits; read the `SKILL.md` you installed, because it has the final say for that task.

## Confirm the computer and the consent

- Confirm which computer has the problem, and that the person using it agreed to the checks. An agent running in WSL, a container or a cloud session is not necessarily looking at the affected Windows PC.
- A work, school or borrowed device follows its owner's policy. Ask before installing anything, and stop if the owner cannot authorize it.
- Remote or attended help is the same rule with an audience: the owner present, the scope agreed, a stop phrase, and a local recovery path.

## Say where the output goes

- A local agent does **not** mean local inference. Command output is often sent to a hosted model as the agent reasons. Say so before collecting anything sensitive.
- The skill adds no telemetry and no automatic upload. The agent, the model provider and the installer have their own data handling.
- Keep raw evidence local, and review a summary before it leaves the machine. The skills' report templates are offline files, not uploads.

## One read-only check at a time

- Explain what will be inspected, why, whether it sends traffic or writes a file, and how long it may run. Then ask.
- Ask before every command, even inside a session that has already started. Diagnostic consent is not consent for a settings change, an install, an elevation or a report file.
- Prefer one named folder, counter, scene or destination over a broad scan. Stop when the next check would not change the decision.

## Keep the evidence honest

- An observation keeps its unit, time, method and scope. A possible cause is labelled as one, with an alternative.
- Missing, denied, skipped or unsupported readings stay missing. They are never zero, and a clean baseline never proves health.
- A single run is a lead. Matched comparisons need the same scene, volume, destination or workload, and an unchanged state between runs.

## Stop, report, and leave the machine as you found it

- Say "stop" and the work stops. Report whether a child process, listener, temporary account or partial change remains.
- Deny unsafe requests rather than negotiating them down: compound commands, whole-drive operations, disabling protections, installing drivers from a log, or permanent approvals.
- A report is a local file: observations, what remains unknown, the next safe step, and the changes made (none by default).
- Hardware recovery, security incidents, unsupported operating systems and data loss go to the appropriate person or vendor, not to more diagnostics.

## What installation does not decide

A skill folder decides instructions. The agent's sandbox and permission rules decide what can run. The provider decides what happens to the text. Your evidence decides what you can conclude. Installing a skill changes only the first one.

The website's [AI-assisted support guides](https://whyismyinternetcrap.com/pc-help) cover installation, permissions, privacy, advice review and the symptom-specific workflows for readers who want the longer version.
