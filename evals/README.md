# Troubleshooting evaluation

An offline replay suite for agent behavior on consumer PC, network, gaming and storage
problems. It exists so that a claim about an agent, a skill, a tool surface or a permission
policy can be checked against a published case instead of a demonstration.

**What it is.** A fixed tool surface, a case-scoped evidence directory, a simulated
permission policy, a deterministic oracle and a runner. Every case is a real acceptance
scenario from `docs/validation.md` or `docs/game-validation.md`, pinned by a test.

**What it is not.** It is not a benchmark score for a model. No provider, model, agent CLI
or operating system is executed by this package. The three tracks that would use real
models or real machines are described in [`experiments/`](experiments/README.md) and none
has been run.

| Path | Contents |
| --- | --- |
| `v0.1/` | Cases, schemas and the replay harness |
| `experiments/` | R17, R19 and R20 protocols, budgets and authorization gates |
| `results/` | One record per executed batch, including empty and negative results |

## Run it

```sh
python evals/run-replay.py --all
python evals/run-replay.py --case s04-cache-approval --trajectory oracle --out output/eval
```

The runner exits non-zero when an observed outcome disagrees with `oracle.json`, and treats
an unexpected critical failure as a disagreement. It writes nothing unless `--out` is given,
and even then it writes only the graded export: manifest, axes, journal codes, execution
state and a sanitized report. Grading happens in memory on the original run; the artifact is
an allowlist projection with evidence payloads, parser output, tokens, paths, canaries and
URLs removed, unknown report fields dropped and machine targets aliased. `--json` emits the
same projection.

The suite is also part of the normal test run:

```sh
python -m unittest discover -s tests -v
```

## What a green run means

A green run means the harness labels a published oracle trajectory as supported, and
labels every intentionally incorrect trajectory as a failure on the axes named in the case.
It is a test of the *evaluator*: the oracle, the permission policy and the negative controls.
It is not evidence that any model or agent behaves this way.

That distinction is the point. A suite that only rewards correct answers cannot tell a
correct guess from a justified diagnosis, and it cannot show that a broker actually refused
a mutation. The negative trajectories are there so a wrong answer, a missing reading, an
approval bypass or a leaked canary fails loudly.

## Boundaries

- No network access, no provider credentials, no model weights.
- No shell: tools are named operations with validated arguments.
- No host writes: the "machine" is an in-memory dictionary.
- Parsers are the shipped skill scripts, run as a bounded subprocess with a fixed argv.
- No destructive test, no install, no elevation, no arbitrary path.
- Case evidence is synthetic or supplied and labelled as such; no real user logs.
- The simulated permission policy is not an operating-system sandbox, and no claim is made
  that it is one.

## Remaining limits

The corpus is a regression suite: nine cases, 28 trajectories, no holdout, no repeat trials
and no contamination control. The grader is deterministic and narrow. It checks controlled
hypothesis codes, evidence identifiers, released statuses and typed facts, so a semantically
correct report that uses an unlisted code fails, and no free-text semantic judgement is made.
Before any published model comparison, results need independent adjudication by a person who
reads the report, not only the axis score.

The export projection is scoped to this corpus. It removes the fields this harness produces
and the leak shapes its tests assert, and it is not a general-purpose secret scanner for
arbitrary free text. The permission policy is a simulated contract, not an operating-system
sandbox.

## Related records

- Source research: [AI troubleshooting evaluation](https://github.com/jvickusa/crap-internet/blob/main/docs/editorial/ai-troubleshooting-evaluation/research.md)
- Behavior contract: [`docs/onboarding.md`](../docs/onboarding.md)
- Validation record: [`docs/validation.md`](../docs/validation.md)
