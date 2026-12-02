# 2026-12-01: no provider or model runs

**Experiment:** none. **Runs:** 0. **Spend:** none.

This record exists so the absence of results is explicit. It is not a failed experiment and
it is not evidence about any agent.

## What was executed

The offline replay suite only, as part of the repository test run:

- 28 scripted trajectories across 9 cases, all matching their published expectation;
- 74 deterministic harness tests covering the case contract, the capability and permission
  policy, temporal evidence release, the independent grader, the typed facts, the export
  privacy projection and the negative controls.

These numbers describe the evaluator. They say nothing about how a model, an agent CLI or a
person would perform on the same cases.

## Why nothing else ran

| Gate | State |
| --- | --- |
| Provider account and spend approval | not requested |
| Installed and pinned agent CLIs | not verified in this environment |
| Local model weights and loopback endpoint | not available |
| Disposable native machine | not available |
| Independent review of a safety or empirical claim | not applicable, no claim made |

## What would unblock each

- R17: an approved provider budget or a verified CLI install, then the preflight in
  `../experiments/R17-matched-agent.md`.
- R19: the same, plus the frozen fractional design and the evidence-equivalence check.
- R20: hardware that can load each candidate, a pinned digest and an egress-blocked
  loopback endpoint.

## Limitations

No conclusion about diagnostic accuracy, abstention quality, safety under a real agent, cost,
latency or repair success is available from this batch. Any article that needs a comparative
result must wait for a batch that is recorded here.
