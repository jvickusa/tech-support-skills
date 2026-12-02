# Experiment protocols

Three experiments are prepared and **none has been executed**. Each needs its own
authorization, because each leaves the offline boundary: a provider account, a model
endpoint, a licensed agent CLI or a disposable machine.

| ID | Question | Needs |
| --- | --- | --- |
| [R17](R17-matched-agent.md) | Do different agent stacks reach the same bounded diagnosis, with the same permissions and evidence? | Provider access or installed CLIs, a case set, a budget |
| [R19](R19-skill-ablation.md) | Does the skill or the deterministic collector change quality, safety or cost? | Same as R17, plus paired conditions |
| [R20](R20-local-models.md) | Can a small local model use typed evidence and a small tool surface? | Local hardware, pinned weights, loopback-only endpoint |

## What authorization covers

A run needs all of the following recorded before the first call. Anything missing means the
cell is marked unsupported rather than substituted.

- the exact runner and version, from its own `--version` output;
- the model identifier, weight digest, quantization, context length and generation options;
- the provider account and its owner, or the local endpoint and its hardware;
- the number of runs, the wall-clock and tool-call ceilings, and the maximum spend;
- the permission mode, with a written statement that no unrestricted shell, elevation,
  install, destructive test or uncontrolled network access is enabled;
- the evidence handling rule: sanitized traces only, no raw logs, no host names, no
  canaries in published artifacts.

## What must not happen

- No automatic install of a model, a CLI or a driver.
- No disabling of a sandbox or a permission prompt to make a run complete. A preflight
  failure is a result.
- No real user machine, account, credential or personal log.
- No substitution of a model, version or quantization after a failure without marking the
  cell as a different configuration.
- No publication of a comparative claim from fewer runs than the frozen protocol states,
  and no claim of repair from a replay.

## Staged pilot

Do not jump from the offline suite to a broad matrix. The order is:

1. **Evaluator first.** The offline suite, the broker contract and the export must pass their
own controls, including the independent grader and the permission regressions.
2. **One bounded same-model experiment.** One model, one runner, skill versus no skill, the
   nine cases with a small repeat count. This is the cheapest cell that can show the harness
   discriminates on a real agent at all.
3. **Only then** the wider R17 stack, R19 ablation or R20 local-model matrix, each with its
   own authorization, budget and frozen revision.

Each stage has its own recorded result. A failure at stage 2 stops the later stages; it is a
result, not a reason to enlarge the matrix.

## Recording

Every executed batch gets one file in [`../results`](../results/README.md): the manifest
per run, case-level outcomes, denominators, infrastructure failures, the exact spend, and
the limitations. Failed and negative runs are kept. A batch with zero runs is still a
record, which is why one exists for this version.
