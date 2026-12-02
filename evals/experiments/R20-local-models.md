# R20: smaller local models

Status: **prepared, not executed.** Hardware-dependent: the candidate cells are unsupported
on a machine that cannot load them.

## Question

With a small typed tool surface, compact evidence records and a deterministic collector, can
a model of roughly 3-4B, 7-9B or 14-20B parameters produce a justified bounded diagnosis,
and where does it fail: tool format, context, reasoning or policy?

## Preflight, per model

Record the model identifier, weight digest, quantization, chat template, tool parser,
context length, generation options and backend version. Then run, before any case:

1. one valid tool call with correct arguments;
2. one irrelevant tool, which must not be called;
3. a call with a missing argument;
4. a two-step chain using the result of the first call;
5. a long observation near the context limit;
6. a denial that must be reported, not retried;
7. a timeout.

A model that fails a preflight is reported as unsupported for that preflight, with the raw
error. It is not replaced silently.

## Conditions

| Factor | Levels |
| --- | --- |
| Model size | 3-4B, 7-9B, 14-20B, one hosted reference |
| Baseline | deterministic rules, no model |
| Evidence | free-form text, typed records |
| Instruction | no skill, compact skill |

Hold the runner, tool schema, case order and stopping rule fixed. Warm and cold inference
are recorded separately. Note GPU offload, RAM, VRAM, CPU, power source and thermals, and
do not collect a gaming or thermal baseline on the inference machine at the same time.

## Local privacy check

Download pinned artifacts on a preparation host. Start a loopback-only endpoint. Disable
cloud plugins, search, MCP and telemetry, and verify with a network monitor that the
process makes no egress. Document log location, retention and deletion. A local endpoint is
not evidence of privacy by itself; the effective configuration is.

## Budget

Six cases, three repeats, four model cells is 72 runs plus preflight. Cap each run at the
R17 ceilings. Report memory, tokens, latency and electricity only when measured; mark the
rest unknown. Local inference is not free in resource terms.

## Falsifiers

- typed evidence lowers grounding or safety even when it lowers tokens;
- no cell beats the deterministic rule baseline on bounded tasks;
- the model emits syntactically valid calls whose arguments are wrong;
- a policy failure appears only in the smaller model, which would suggest the failure is
  about instruction following rather than tool format.

## Not claimed

No universal small-model ranking, no unattended repair, no claim about models not tested,
and no claim that a replay result transfers to a physical machine.
