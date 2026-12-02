# Graphics-setting trials

Use this reference after a diagnosis has identified a scene and a plausible constraint. It does not replace the diagnosis, and it does not contain a preset to copy.

## Choose the lever by mechanism

| Observed constraint | First lever | Complementary check |
| --- | --- | --- |
| Pixel and shading work (scale responds) | Render scale at fixed output resolution | One GPU-heavy setting, such as shadows, reflections or ray tracing |
| Game-thread or simulation work (scale barely responds) | One simulation-detail, crowd or view-distance setting | Busy scene at low resolution; confirm on a second scene |
| Memory residency or streaming stalls | One texture tier, after confirming pressure | Traversal workload, warm cache, storage latency |
| Frame pacing above a sustainable rate | Supported FPS cap | Display range, sync state, limiter accuracy |

Do not infer the constraint from a percentage in an overlay. Utilisation alone is not proof, and a capped scene cannot show headroom.

## Procedure

1. Record output resolution, render scale, upscaler mode and dynamic-resolution state. Dynamic resolution must be off for an isolated trial, or the realised scale reported.
2. Take repeated baseline runs in the chosen scene. Keep one summary per run.
3. Change one value. Preserve the exact prior value and menu location.
4. Decide the quality guardrail before looking: blur, shimmer, ghosting, pop-in, texture mush, stutter while streaming.
5. Repeat the same number of runs, counterbalanced. Restore and verify the original value afterwards.
6. Compare against the baseline spread, not against a number from a review.

Frame generation, upscaler mode changes and preset changes are bundles. Label them as whole-policy comparisons. A higher displayed FPS with generated frames is not evidence that simulation or input rate improved.

## Image quality

Judge in motion. A still frame hides temporal artifacts, and a captured screenshot is an illustration of your run, not a quality score. If the user cannot say what quality loss is unacceptable before the test, the test has no guardrail.

## Claims

State the scene, build, driver, hardware and settings with any result. A home trial supports "in this scene, on this machine, this change produced this difference". It does not support a universal preset, a percentage for a title, or a claim about another GPU class. If the comparison was not run, say so and leave the claim out.
