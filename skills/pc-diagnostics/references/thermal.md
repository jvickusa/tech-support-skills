# Thermal evidence: CPU and GPU

Use this reference when the described symptom is heat, fan noise, throttling, a clock that will not hold, or performance that falls off over time. It explains what a temperature reading can support and what it cannot. It does not contain a safe temperature.

## What a reading needs before you interpret it

Every temperature needs six things attached: the device, the sensor label, the unit, the time, the source tool, and a matching published limit for that exact model. If any of them is missing, the reading is an observation without a claim.

| Field | Why it matters |
| --- | --- |
| Device | CPU package, one core, GPU edge, GPU hotspot, memory junction, motherboard socket, firmware zone and battery are different measurement domains |
| Sensor label | The label as the tool prints it, not a paraphrase you chose |
| Unit | Degrees Celsius is common; some firmware exposes tenths of a kelvin |
| Time and window | A peak cannot show duration, and a single sample cannot show a trend |
| Source and version | Two tools can expose the same sensor differently, or name a different one identically |
| Model limit | Compare with the specification for the exact SKU, not a family or a chart |

Rewrite the observed label into a semantic kind before reasoning about it:

- `junction` or `package` — a die-level limit is expressed against this
- `core` — usually one sensor per core; the maximum is not a spatial average
- `edge` — a controller-level GPU reading, not the hottest point
- `hotspot` or `memory_junction` — separate thermal domains on supported GPUs
- `firmware_zone` — a platform thermal zone used for policy; not the CPU die
- `skin` or `ambient` — comfort measurements, never silicon limits

If the label cannot be mapped, keep it as unknown. Do not infer a missing hotspot from an edge reading, and do not treat an ACPI zone as a CPU thermometer.

## Published limits, with scope

| Exact model | Published metric | Value | Do not generalise to |
| --- | --- | --- | --- |
| Intel Core i9-14900K | Junction / maximum operating temperature | 100 °C | Case temperature or other Intel parts |
| AMD Ryzen 7 7800X3D | Tjmax | 89 °C | Other Ryzen 7000 parts |
| AMD Ryzen 9 7950X | Tjmax | 95 °C | A target for every workload |
| NVIDIA GeForce RTX 4090 reference | Maximum GPU temperature | 90 °C | Hotspot, memory junction, partner cards, laptops |

Treat these as examples of how narrow a limit is. Find the reader's own value on the maker's product page or the OEM system documentation, and distinguish maximum operating, target, slowdown and critical or shutdown thresholds. When the exact value is absent, leave it unknown and work from warnings, behaviour and vendor support.

## Limit reasons and what they separate

Temperature describes load. Limit reasons describe policy. They answer different questions.

| Signal | What it separates | Common mistake |
| --- | --- | --- |
| Thermal limit reason while temperature rises and clocks fall | Cooling, airflow or ambient | Reporting the peak instead of the reason |
| Power or current limit with normal temperatures | Designed power behaviour, adapter or OEM profile | Calling it overheating |
| Idle reason during a stutter | The component was not the limiter | Blaming the GPU for a CPU or streaming stall |
| Cumulative counter increased since boot | Historical activity | Reading it as a current restriction |
| No flag and no sensor available | Unknown | Treating absence as healthy |

On laptops, CPU and GPU often share a thermal and electrical budget. A GPU clock drop while the CPU is loaded may be the shared budget rather than failed cooling. Record the power source, the OEM profile and whether the discrete GPU was active.

## Acquiring a limit reason without guessing

Ask for the tool that is already installed, and read the flag for the sample in question. Do not invent a reason from a temperature.

```powershell
nvidia-smi --help-query-gpu
nvidia-smi --query-gpu=timestamp,clocks.current.graphics,clocks.max.graphics,temperature.gpu,clocks_throttle_reasons.active --format=csv,noheader
```

- `clocks_throttle_reasons.active` is a **bitmask for the sample just taken**. Decode it into the individual flags the help output lists, such as `clocks_throttle_reasons.hw_thermal_slowdown` or `clocks_throttle_reasons.sw_power_cap`, or query those fields as named columns.
- Newer drivers may expose `clocks_event_reasons.*` instead. Confirm the field names on the installed version; if neither family appears, the signal is unavailable.
- Compare `clocks.current.graphics` with `clocks.max.graphics` to see whether the device believes it is below its ceiling.

AMD does not publish a named throttle reason on every part. The Adrenalin performance overlay shows temperature, junction temperature where supported, power and clocks. On Linux, `rocm-smi` and `pp_dpm_sclk` give current clocks and power, not a reason. Record `unavailable` rather than inferring one.

Intel XTU exposes thermal, power-limit and current/EDC indicators on supported chips; AMD vendor tooling exposes package power and current where the product supports it. Whatever the label, record it verbatim and state whether it is a current flag or a cumulative counter.

## Decision table

| Aligned observations | Plausible explanation | Next discriminating check |
| --- | --- | --- |
| High temperature, stable effective clock, task completes normally | Boost using available headroom | Noise or comfort question; otherwise stop |
| Rising temperature, thermal flag, falling effective clock, longer task | Thermal restriction is plausible | Improve airflow within the maker's instructions and repeat the same task |
| Falling clock and throughput with a power flag and no thermal flag | Power policy, adapter or shared budget | Correct charger and supported profile |
| Clock and temperature fall together | Demand dropped, or already limited | Inspect the samples before the drop |
| Low clock, low utilisation, task fine | Low demand | Stop; do not force maximum clocks |
| Hotspot or memory reading high, edge normal | A different thermal domain | Compare the same sensor over time on the same device |

Report the counterevidence with the finding. A temperature that did not correlate with the slowdown is useful evidence, not something to omit.

## Safe actions and stop conditions

One reversible step at a time: unobstructed vents and a firm flat surface, a documented OEM power or fan profile with its previous value recorded, a workload or frame cap, and — on a desktop with the machine off — dust removal according to the case maker's instructions.

Stop at once when you see or the user reports smoke, flame, hissing, or a burning or chemical smell. That can be a battery or component fire in progress: tell the user not to handle, move or unplug the device, to leave the area, and to call local emergency services. Do not ask for another measurement.

Route to the manufacturer when you see or the user reports a swollen or deformed battery, liquid damage, a firmware fan error, grinding or scraping, or repeated abrupt shutdowns. Do not run another load test to confirm it, and never ask a user to handle a device that is hot, smoking or swollen in order to gather evidence.

Never recommend: disabling thermal protection or a thermal trip, raising power or current limits as a diagnostic, forcing minimum processor state to 100%, undervolting or overclocking to "test" a limit, replacing thermal paste as a first step, blocking vents to reproduce heat, or synthetic power-virus stress on a machine that is already shutting down.

## Optional local collection

`scripts/collect-hardware.ps1 -Section Thermal -Preview` shows exactly what the bounded collector would query, including its time budget and device caps. It attempts a firmware thermal zone read with an explicit CIM operation timeout, which is often absent or meaningless for CPU temperature, and a single read-only `nvidia-smi` query when that tool is installed. Fields the driver reports as `N/A`, `[Not Supported]` or a non-numeric value stay unavailable, and a row with the wrong column count is reported as an error. The collector is a bounded snapshot, not a monitor: its limit-reason field is not collected at all, so a throttle reason from it must never be claimed.

The collector does not install software, elevate, write files or change any limit. A browser cannot read these sensors, and a hosted chat session cannot either: ask the user for a current reading or a report they already exported.

## Handoffs

- Frame timing, stutter and benchmark scenes belong to `game-diagnostic`. Ask for its capture rather than duplicating frame collection here.
- One-variable changes with rollback belong to `game-optimizer` when installed.
- A machine that powers off abruptly belongs with the [incident timeline](incidents.md) and the crash workflow, not with another thermal run.

Primary sources for the claims above are listed in the [source record](provenance.md) and in the site's thermal research.
