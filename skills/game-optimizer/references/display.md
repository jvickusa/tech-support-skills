# Display, sync and input-latency trials

Frame time, pacing and input latency are different quantities. This reference keeps them apart and records which endpoint an experiment actually covers.

## Domains

| Domain | Typical evidence | Common misuse |
| --- | --- | --- |
| Frame pacing | Per-frame intervals, percentiles, over-budget share | Treating an average as smoothness |
| Display latency | Version-specific tool columns or a supported marker | Comparing it with frame time as if units matched |
| Physical click-to-photon | High-speed camera and reproducible stimulus, or validated hardware | Claiming it from frame timing |
| Network delay | Ping, jitter, loss, game telemetry | Calling a local setting a fix for a route |
| Game tick / simulation | In-game behaviour, developer tools | Inferring it from a single busy core |

If the endpoint is unavailable, report the proxy and say so. Do not upgrade a frame-time improvement into a latency result.

## Supported controls

In-game low-latency modes, driver queue hints, frame caps, VSync, variable refresh rate and windowed-game presentation are the documented candidates. Each is conditional on game support, driver version and display capability. An absent menu entry means the feature is unavailable; do not emulate it with registry edits.

Obsolete vendor features stay out. If a guide recommends a withdrawn anti-cheat-sensitive feature, do not follow it and do not install an older driver to recover it.

## Display facts to record

- Active refresh rate from Windows advanced display and the monitor's own menu.
- VRR range from the monitor documentation or OSD, not from a checkbox.
- Whether the display reports a live refresh rate, and whether it moves under load.
- Cap target, achieved rate and the limiter used.
- Presentation mode, HDR state and any overlay or windowed optimisation.

## Test order

Test one factor at a time: baseline uncapped with sync off, then sync, then a sustainable cap, then VRR inside the display's range. Confirm the effective state after any restart. A cap above what the scene sustains produces ceiling excursions, which look like a broken VRR implementation but are a cap-value problem.

A cap can reduce queueing and tighten pacing; it can also add waiting. Neither direction is universal. Without a latency endpoint, report pacing and the visual observation (tearing) and leave the latency claim open.

## Claims

"VSync off lowered latency by 11 ms" is a claim about one endpoint on one machine. Prefer "the supported marker improved and tearing appeared". Tearing and perceived smoothness are user observations; record who observed them and how.
