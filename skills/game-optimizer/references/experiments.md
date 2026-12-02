# Controlled experiment

Scope game/version, OS/driver/hardware, target FPS/quality/latency, AC/battery, scene/save, resolution/render scale, refresh/cap/VSync/VRR, ray tracing/upscaling/frame generation, power state and relevant background work. If no findings exist, begin read-only: reproduce and identify plausible CPU/GPU, memory/I/O, thermal/power or network mechanism. Do not tweak every category.

Use a built-in benchmark or identical route/replay. Optional starting window: 60–120 seconds warm-up and 60–120 seconds capture; cold-start/shader or degradation symptoms require separate matched windows. Agree on extended tests. Preserve normal conditions. Repeat baseline to estimate noise, test one variable, and repeat/A/B/A when useful. Multiplayer variance, changed patches, caches, background load or different capture tools can invalidate comparison.

## Design before collecting data

Declare these before the first capture. If you cannot state them, the experiment is not ready.

1. **Question and comparison.** One factor, state A and state B, in named units.
2. **Primary metric.** One endpoint, such as average FPS, p99 frame time or a supported latency marker. Exploring many metrics after the fact invents winners.
3. **Minimum worthwhile change.** The difference the user would actually notice, in that metric's units. It is the decision threshold, not a significance test.
4. **Guardrails.** Quality, stability, temperature, noise, recording health, battery life. A guardrail failure outranks a better average.
5. **Sample plan.** Matched pairs and, where reboots or sessions intervene, blocks. Six pairs is a reasonable starting target; three or four is reportable but leaves a wide interval.
6. **Exclusions and stop conditions.** What makes a run invalid before you see it, and what ends the trial (thermal warning, crash, cancellation, lost capture).

Run an A/A pilot first when the workload or tool is new: two sets of identical-state runs. It measures practical noise and capture overhead. If identical runs differ by more than the intended margin, no A/B result from that workload can resolve the change. Improve the workload instead of adding runs.

## Order, blocks and warm-up

Interleave matched pairs rather than running all of A and then all of B. Balance the order in advance — AB, BA, BA, AB, AB, BA is the shape — and record the seed used to generate it. `scripts/plan-runs.py` produces a balanced order from a recorded seed with the same contract as the website planner; the run list is reproducible and contains no measurements.

- **Two supported designs.** A reversible change uses `--design counterbalanced-pairs`: balanced, seeded, alternating order, and the only design that supports a paired interval. A permanent change — a hardware swap — uses `--design sequential-before-after`: every A capture before the change, every B capture after it, reported as two descriptive groups with no interval, no decision, and an explicit statement that matched-pair inference does not apply. Never silently pair unrelated before and after samples, and never count repeated captures in one session as independent reboot-level observations.
- **Declare the independent unit.** `--independence independent-units` records that one matched pair is one independent observation, `restart-scoped` that each pair describes one session state, and the default `unconfirmed` records nothing. A counterbalanced order is a scheduling property; it does not establish independence by itself. Only `independent-units` unlocks the paired decision, and the summary reports the sessions that actually contributed rather than the block count you planned.
- **Lock the plan before recording.** Confirm the plan before entering values. The objective, the factor and its labels, the order seed, the primary metric, the margin, the pair and block counts and the guardrail definitions are then frozen, so a recorded value cannot be relabelled as a different metric. Revising the plan is an explicit action that clears the values and the guardrail outcomes it would invalidate.

- **Blocks.** Distribute pairs across sessions or reboot blocks with the planner's block field. Five captures after one reboot are one observation of one system state, not five independent ones.
- **Restart-dependent changes.** Driver installs and power-plan changes may need a restart; the Windows 11 Game Mode toggle does not. When a restart is part of the protocol it is an experimental control: reboot both states, with equal restart, wait and warm-up, and treat each block as one observation of one system state rather than as a requirement of the feature.
- **Warm and cold are different questions.** Shader compilation and asset streaming make the first run after launch different from the tenth. Pick one stratum, or report them separately with the same protocol.
- **Keep the workload constant.** Same build, scene, camera, difficulty, weather/seed where available, resolution, scale, cap, sync, generation state and background load. Note anything that cannot be held constant.
- **Instrumentation is a condition.** A capture tool or overlay can cost performance. Use it in both states, or absent from both states, and record which.

## Run-level statistics

Frame intervals are temporally dependent. Treating each frame as an independent observation produces falsely narrow uncertainty. Use one summary per run; the matched pair difference is the experimental unit.

For each state report: number of runs, mean, sample standard deviation, coefficient of variation (`SD / mean`, positive ratio metrics only), minimum and maximum. Baseline variation is context, not a threshold: a change smaller than the baseline spread has not been demonstrated.

For each usable pair compute `delta = B − A` in native units, then transform for direction: a lower-is-better metric such as p99 frame time uses `effect = −delta`, so positive always means better. Report every pair value, the mean, the median, the pair-to-pair SD and the number of pairs. Optionally report `mean effect / |baseline mean|` as a relative change; never divide by zero and never mix FPS and milliseconds.

With at least two pairs, a 95% paired interval is `mean ± t(n−1, 0.975) × SD / √n`. The interval describes the mean difference under an approximately symmetric, independent-pair model. Fewer pairs, one session or a changed scene make it descriptive. Do not bootstrap frames, and do not describe an interval as a probability that the change works.

Keep the decision as conservative as the recording. Zero pair-to-pair spread, an interval narrower than the smallest step the recorded values can show, and fewer than three pairs are `not enough usable evidence`, not a precise result: the arithmetic can look exact when the measurement cannot. Harm is still reported when the interval sits below minus the margin, however coarse the interval is.

## Decision vocabulary

`scripts/compare-runs.py` and the website comparator emit the same words. Use them in reports.

| Decision | Condition |
| --- | --- |
| improvement | Interval lower bound above the chosen margin, and guardrails hold |
| degradation | Interval upper bound below minus the margin, or a guardrail failed |
| equivalent | Whole interval inside ±margin; the change does not matter at that size |
| inconclusive | Interval spans the margin or zero on both sides |
| insufficient-evidence | Fewer than two usable pairs, no margin chosen, or one state missing |
| incomparable | Scene, build, tool, stream or unit changed without a declared package comparison |

A wide interval is not proof of no effect. An equivalence claim needs a predeclared margin and a sufficiently narrow interval. Reverting an inconclusive change is a risk decision, not a claim that it did nothing.

## Comparability

Match `game`, `build`, `scene`, `tool`, `method`, `intervalKind`, `frameKind`, units and any metric definitions across runs. A missing condition is not equal to a present one.

A genuine hardware upgrade changes several conditions. Set `comparisonScope: "package"` and list the differing keys in `declaredChanges`. Only hardware, driver, OS build, display and power-profile keys may be declared; scene, tool, metric and unit differences always stop the comparison. Declaring a package difference permits the comparison; it does not attribute the effect to a component.

## Scripts

Both scripts are optional and local. Neither executes a benchmark, changes a setting or contacts the network, and the basic workflow still works with paper or a reviewed text summary.

```bash
python3 skills/game-optimizer/scripts/plan-runs.py \
  --objective "Smoother courtyard on a warm repeat" \
  --factor "Windows Game Mode" --a "Game Mode off" --b "Game Mode on" \
  --pairs 6 --blocks 2 --seed courtyard-2026-12 \
  --metric averageFps --unit fps --direction higher --margin 3 \
  --guardrail "Image quality accepted" --out plan.json
python3 skills/game-optimizer/scripts/compare-runs.py plan.json
```

The manifest is `matched-run-manifest` version 1: `primaryMetric` (id, unit, direction, minimumWorthwhile), `guardrails` with a `met` value, `conditions`, `independence`, optional `comparisonScope`/`declaredChanges`, and `runs` with `id`, `pairId`, `state`, `status`, `conditions`, `note` and `metrics`. Fill one value per run, set `status` to `ok` (or `excluded`/`missing`), then compare.

`evidence` is `planned`, `synthetic` or `observed`, and it is declared, not inferred. Practice values stay `synthetic` through review, editing, export and re-import; editing an invented value does not promote it, and a document is not `observed` merely because some runs failed or were excluded.

Required conditions need a usable value in both states. An absent, null or blank game, build, scene, capture method or version, metric definition, frame stream or workload leaves the comparison unestablished, and two nulls are not a match. A declared package change needs a recorded, stable value in each state; the declaration alone is not evidence. Keep each run's exclusion note, because it is the only record of why a pair is missing.

Compare the same metric definitions: frame-time p50/p95/p99/max, average FPS, over-budget count, sample count/duration, plus relevant quality/latency/power signals. Define percentiles and units. Per-frame intervals and overlay interval averages are different; generated/displayed frames are different from rendered frames. FPS is not input latency. Align timestamps before claiming coincidence; otherwise compare windows. Unavailable sensors remain unavailable.

For `frametime-v1`, use finite positive millisecond intervals, nearest-rank p50/p95/p99 (one-based `ceil(percent * n / 100)`), maximum, and average FPS `1000 / mean(ms)`. Exact-count 1% low uses `1000 / mean(ms)` over exactly the slowest `ceil(n / 100)` intervals, including only that count when values tie. Show the tail count and flag fewer than ten contributors. Count strictly above `1000 / target FPS` against the valid count, and label any fraction of total interval time separately. Report exclusions and keep unavailable values missing.

When available, accept the `frametime-v1` output from the optional game-diagnostic offline script as one per-run observation. Match `intervalKind`, `frameKind`, units, source version, window, budget and method before comparing. Treat `evidence: synthetic` as practice data. A `provided` label still needs acquisition notes and a verified stream. Keep partial or unavailable summaries labeled. This workflow works with a reviewed text summary if game-diagnostic or Python is unavailable.

For thermal or power experiments, include workload time before each window and sensor cadence. Record the primary metric, meaningful change and quality/stability limits before testing. Report per-run baseline variation and repeated paired differences if available. Keep clock alignment explicit when using `pc-diagnostics` observations as corroboration.

Before action, record: finding/evidence IDs, current state, exact command/UI action, backup path if needed, expected signal, acceptable tradeoff, risk, approval scope (including rollback), test, rollback, after state, measured effect and final state. No automatic change executor or generic snapshot can safely restore arbitrary OS/game state.

Prefer temporary game-local tests. Do not bundle preset, cap and power changes. If a setting requires restart, keep restart/warm-up conditions comparable and obtain any missing disruption approval. On failure/cancellation, stop capture, retain useful evidence and restore this experiment's changes if authorized. Do not terminate unrelated recording sessions or delete unrelated files. A driver/OS update may not have reliable rollback: disclose that and use a recovery plan, never promise reversibility.

Stop once objective is met, available evidence is exhausted or recovery is unresolved. Report neutral/uncertain outcomes plainly; normal variation is not an improvement.
