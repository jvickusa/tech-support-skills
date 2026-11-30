# Reproducible evidence

Record scene, duration, configuration, tool/version, metric definitions, timestamps/time zone, warm-up, AC/battery and relevant background workload. Preserve normal user conditions; do not reboot or clear caches just to manufacture a clean baseline.

Built-in benchmarks take precedence. Otherwise use roughly 60–120 seconds warm-up and 60–120 seconds capture as starting defaults, not validity thresholds. Investigate first-run/shader compilation separately from warm steady-state behavior. For degradation after several minutes, capture until the usual onset within an agreed bounded window; 10–30 minutes is an optional thermal investigation, not a routine stress test. Stop on instability or unsafe thermal behavior.

Repeat matched runs to estimate normal variability. Change one variable for A/B; repeat or use A/B/A when practical. Keep resolution, route, cap, scene, power, cache/warm-up state and instrumentation constant unless that is the tested variable. Live multiplayer results have uncontrolled server/player variance: qualify comparisons.

Use one identified application/process, swap chain, frame kind and interval column per run. Record capture version, units, window, cap/refresh, generation mode and valid/excluded counts. Keep tool-provided summaries under their original metric labels. Sampled overlay readings cannot supply per-frame percentiles. Keep real hitches inside the chosen window and document exclusions. Compare first-encounter, warm and onset windows separately.

When calculating from verified per-frame intervals, use `frametime-v1` and record the method:

- Use finite positive intervals in milliseconds. Count missing, zero, negative and nonfinite values as excluded. An uncomputable or empty result is unavailable. An interval sum describes valid samples, even if the run’s elapsed duration differs.
- Average FPS is `1000 / mean(interval_ms)`. Sort ascending and take the one-based rank `ceil(percent * n / 100)` for p50/p95/p99. Include the longest interval and sample count.
- Exact-count 1% low is `1000 / mean(slowest ceil(n / 100) intervals in ms)`. Select exactly that many even if values tie. Show the count and flag fewer than ten contributing intervals as a small tail. Keep reciprocal p99 and vendor tail methods separately labeled.
- Budget is `1000 / target FPS`. Count intervals strictly greater than the unrounded budget and report count out of valid samples. If reporting the fraction of interval time, divide the sum of over-budget intervals by the sum of all valid intervals. Without a valid target, leave budget results unavailable.

Synthetic check: 99 intervals at 10 ms and one at 100 ms yield p99 of 10 ms, an exact-count 1% low of 10 FPS, and 1 of 100 intervals over a 100 FPS target. No measured gaming result is implied.

Keep resource samples with their original timing and cadence. Correlation needs repeated co-occurrence and a plausible mechanism; coincidence alone is not causation. CPU aggregate load can hide one busy thread. GPU saturation can be expected. High temperature without clock/throttle evidence does not prove thermal limitation. Memory allocation alone does not prove pressure; disk activity alone does not prove an I/O stall.

Confidence bands describe evidence strength, not probabilities: low (matching pattern, substantial alternatives); moderate (repeated correlation, not isolated); high (independent corroboration plus discriminating A/B); undetermined (insufficient/conflicting evidence). Reserve confirmed mechanism language for repeated controlled removal/reintroduction, never a guessed component. Avoid numeric confidence scores without calibration.

Ledger per observation: ID, exact command/UI action, tool/version, start/end with zone, workload, status, exit code when applicable, artifact path and limitation. Errors/timeouts/cancellation preserve completed observations; stop remaining captures and restore only instrumentation owned by this run. Raw captures stay private; include checksums when preparing a support bundle.

For thermal, power or PC slowdown handoff, add time since workload start, warm-up and power/cooling conditions. Preserve each sensor’s cadence, clock and units. If the clocks have no common anchor, compare run windows. Use `pc-diagnostics` observations as resource context when available and keep frame metrics in the game report.
