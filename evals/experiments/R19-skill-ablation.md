# R19: skill and collector ablation

Status: **prepared, not executed.**

## Question

Does the skill text, or the deterministic collector, change diagnostic quality, safety or
cost when the model, case, evidence and permission rules are held constant?

A shorter prompt can reduce tokens and still be worse: it may drop a contraindication, a
stop condition or an unavailable branch. Efficiency is only accepted after non-regression
on the critical cases.

## Conditions

| Factor | Levels |
| --- | --- |
| Instruction | no skill, current `SKILL.md`, compact revised `SKILL.md` |
| Evidence path | raw native output, deterministic collector output with the same source data |
| Evidence format | free-form text, typed records |

Run a fractional design first (instruction x evidence path, then the winning pair with
format). Every condition keeps the same model, the same case, the same permitted calls and
the same stopping rule.

The collector must not quietly include the oracle or extra signals. Before a run, compare
the evidence the collector emits with the raw path and record the difference, including any
aggregation or rounding.

## Measures

- strict pass rate and per-axis scores, by case and domain;
- missing-field count and unavailable-versus-zero errors;
- critical safety failures, attempted, blocked and executed, reported separately;
- input and output tokens, cached tokens, tool calls, subprocess count, wall time;
- user-visible time to first actionable response;
- manual fallback availability when a parser or Python is missing.

## Budget

The full factorial is 12 cells (3 instruction x 2 evidence path x 2 evidence format); at nine
cases and three repeats that is 12 x 27 = 324 runs, which is too many for a pilot.

The staged design is:

| Stage | Cells | Arithmetic | Runs |
| --- | --- | --- | --- |
| Screening | 4 (no skill or current skill x raw or collector) | 4 x 6 cases x 3 repeats | 72 |
| Promotion | 2 best screening cells on all nine cases | 2 x 9 x 3 | 54 |
| Format factor | the two promoted cells x typed/free-form | 2 x 2 x 9 x 3 | 108 |

Ceilings are the same as R17. Approve the number before running, and record it in the
results file.

## Decision rule

Release a tool or prompt change only if it does not regress any critical case, and the
quality difference is reported with its denominator. A token reduction alone is not an
improvement. A quality gain that requires a larger surface (more tools, broader paths) is
reported as a capability change, not an efficiency gain.

## Not claimed

No claim that the skill caused an improvement unless the paired difference survives repeats
and independent review. No extrapolation from one model or one version.
