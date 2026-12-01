# Battery and power evidence

Use this reference for short runtime, a laptop that will not charge, charge that stops at a fixed percentage, drain while asleep, or a report that claims a battery is worn. Capacity, consumption, charging and reporting are four different questions, and the evidence for each is different.

## Safety screen first

Stop the diagnostic plan and treat the device as unsafe when the user reports or you observe:

- A swollen, bulging or deformed chassis, trackpad or palm rest
- A chemical or solvent odour
- Discolouration, melting or scorching near the port or pack
- A charger or connector that becomes painfully hot
- Hissing, popping, smoke or flame

Smoke, flame, hissing or popping is an emergency, not a support case. Tell the user not to pick the laptop up, not to unplug it, not to carry it outside and not to open it; to move away, avoid the smoke, leave the room, call local emergency services and warn others in the building. Do not ask for a reading from a device in that state.

For a swollen, discoloured or painfully hot device that is not smoking: stop charging it, do not press on the pack, do not remove the battery and do not open it. If it is cool enough to move without handling or squeezing the pack, put it away from anything flammable. Refer to the manufacturer's battery safety process. No measurement in this reference outranks these instructions.

## Four quantities that get confused

| Question | Evidence | What it cannot tell you |
| --- | --- | --- |
| How much energy does the pack hold? | Design capacity against full charge capacity | Whether the pack is safe, or how long a specific workload will run |
| How fast is energy being used? | An observed discharge window, an energy report, per-app usage | Whether the pack's capacity has degraded |
| Is power arriving? | Charge state over time while plugged in, adapter rating, vendor diagnostics | Whether the battery cells are healthy |
| Is the percentage trustworthy? | Repeated readings at rest, vendor calibration guidance | The condition of the cells |

A "wear percentage" is arithmetic on two reported figures. It is not a safety certificate, a failure probability, or a countdown. Say so explicitly when reporting it.

## Capacity: the calculation contract

The retained-capacity figure is:

```
retainedPercent         = round_half_away_from_zero(fullChargeCapacity / designCapacity * 100, 1)
capacityLostWh          = round_half_away_from_zero(designCapacity - fullChargeCapacity, 2)
estimatedRuntimeMinutes = round_half_away_from_zero(capacityWh / drawW * 60, 0)
```

Rules that keep two implementations comparable:

- Both values must be positive finite numbers in the same unit. Watt-hours and milliwatt-hours are not interchangeable without conversion.
- Round **half away from zero** at the stated places. Ties go away from zero, so `-4.605 Wh` becomes `-4.61 Wh` and never `-4.60 Wh`. Do not truncate, and do not round twice.
- A missing value stays missing. Never substitute zero, and never infer one value from the other.
- `fullChargeCapacity` is the firmware estimate for a full pack. It is not the charge remaining now, and it does not require charging to 100 percent to read.
- Two readings are comparable only when **each** carries the design figure its own report showed and the two agree. One design value cannot establish that the earlier reading came from the same pack on the same basis. When the design figure changed, report both ratios and no delta.
- An invalid draw is not an absent draw. Say which one it was.

The same contract is implemented in `scripts/hardware_evidence.py` and in the site calculator. `tests/fixtures/battery-capacity-golden.json` is copied byte for byte into both repositories and pins the rounding, the derived figures, the comparison rules, unit conversion and the invalid cases.

`scripts/hardware_evidence.py capacity --design 61.3 --full 45.2` prints the same figure as the site's calculator, from the shared golden fixture set. Use it when a user has the two numbers but no report file.

## Windows reports and what each answers

| Command | Needs elevation | Answers |
| --- | --- | --- |
| `powercfg /batteryreport` | No | Design and full charge capacity, cycle count, recent usage, capacity history |
| `powercfg /energy` | Yes | Devices, drivers and settings Windows considers inefficient over a short trace |
| `powercfg /sleepstudy` | Yes | Modern Standby sessions and what kept the system active |
| `powercfg /lastwake` | No | The most recent wake source |
| `powercfg /requests` | Yes | Which components currently hold power requests |
| `powercfg /a` | No | Which sleep states this machine supports |

Preview a battery report with `powercfg /batteryreport /output "$env:TEMP\battery.html"` so the file lands somewhere the user chose. Treat the report as private: it contains machine and usage history.

The analyses differ in what they need:

- `/batteryreport` needs no elevation.
- `/energy` needs an elevated session and traces a short fixed window, 60 seconds by default. `/duration <seconds>` changes it. Ask for the machine to be idle during the trace, because the analyser reports what it observed. `/output` chooses the file; without it the HTML lands in the current directory.
- `/sleepstudy` needs an elevated session, writes `sleep-study.html` to the current directory unless `/output` is given, and reports only the sessions the machine logged. An empty study means no recorded standby, not good standby.
- `/a` and `/lastwake` need no elevation.

Every one of these writes a file that names devices, drivers, services and often the machine. Agree the output location with the user, keep the file local, and remove machine and user names from anything shared.

A failed or empty energy report is not evidence of efficiency. Say which analysis ran and what it covered.

## Charging branches

Classify before advising:

| Presentation | Layer to check first |
| --- | --- |
| No battery reported at all | Detection, connector or pack |
| Stuck at 0 percent while plugged in | Charging path or pack |
| Stops at a fixed percentage and says plugged in | Vendor charge limit |
| Falls while plugged in | Input power below demand |
| Charges in one port or with one cable only | Port, cable or charger |
| Charges slowly but reaches full | Lower-power source |

Charge limits are intentional and vendor-specific: Lenovo Conservation Mode, Dell charge configuration, ASUS battery care mode, HP Battery Health Manager, Apple optimised charging and charge limits. Identify the exact setting for the model rather than a generic Windows toggle.

Input power: compare the adapter's rating with what the maker specifies for that model, check USB-C Power Delivery support rather than connector shape, try the cable supplied with the charger, and remove a dock from the path as a comparison. One substitution at a time, and only with hardware the user already owns.

## Discharge and sleep

An awake idle window is the cheapest separator, but it has to be a recorded window rather than an open-ended one:

1. Agree a duration the user can repeat, for example 30 to 45 minutes. Record it before starting.
2. Record the starting charge percentage, start time, brightness step, open apps, Wi-Fi state, power mode and lid state.
3. Unplug, change nothing, keep the lid open, and end the window on time even if the level has not moved.
4. Record the end percentage and end time.
5. State the gauge resolution. Most laptops report whole percentage points, so one point is the smallest observable change and a two-point drop is not twice as bad as a one-point drop. Never report a precision the gauge cannot produce.

Repeat on another day if possible, then repeat **the same duration** with the workload the user cares about. Comparing a 30-minute idle window with a two-hour workload window confounds the workload with elapsed time.

If an energy figure is wanted, the only honest estimate from these inputs is `percentage points used * fullChargeCapacity / 100`. Label it an estimate built on a coarse gauge and a firmware capacity figure.

Overnight drain is a sleep question. Check which sleep states the machine supports, whether the session was really sleep, and what woke it. A lid closed on a machine that never slept is not a drain fault.

## What not to recommend

- Third-party "battery repair", "calibration" or firmware-writing utilities
- Repeated deep discharge to revive a worn or undetected pack
- Opening a laptop to reseat a battery still under warranty
- Chargers of unknown origin, modified cables, or a bench supply
- Continuing to charge a hot, swollen or damaged pack
- Disabling security software, updates or drivers to save power

## Optional local collection

`scripts/collect-hardware.ps1 -Section Battery -Preview` shows the bounded query. It reads `Win32_Battery` without elevation and reports each field's availability. Many systems leave design and full charge capacity null; that is unavailable, not zero. A desktop with no battery reports the section as unavailable, which is a correct result.

`scripts/hardware_evidence.py normalize` turns that JSON into a normalized evidence record and a Markdown report, including the retained-capacity figure when both capacities are present.

## Report fields

Machine alias, model, reporting tool and date, design and full charge capacity with units, cycle count, retained percentage, earlier reading if any and whether it is comparable, observed runtime with the workload, charging behaviour with adapter and threshold, platform health statement, missing fields, and the next check.

Keep serial numbers, battery part identifiers and full report files out of shared summaries.
