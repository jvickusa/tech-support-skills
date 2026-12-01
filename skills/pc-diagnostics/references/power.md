# Battery and power evidence

Use this reference for short runtime, a laptop that will not charge, charge that stops at a fixed percentage, drain while asleep, or a report that claims a battery is worn. Capacity, consumption, charging and reporting are four different questions, and the evidence for each is different.

## Safety screen first

Stop the diagnostic plan and treat the device as unsafe when the user reports or you observe:

- A swollen, bulging or deformed chassis, trackpad or palm rest
- A chemical or solvent odour
- Discolouration, melting or scorching near the port or pack
- A charger or connector that becomes painfully hot
- Hissing, popping, smoke or flame

Do not charge the laptop, do not press on the pack, do not open it and do not attempt a cell repair. Refer to the manufacturer's battery safety process. No measurement in this reference outranks that instruction.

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
retainedPercent = round_half_up(fullChargeCapacity / designCapacity * 100, 1)
```

Rules that keep two implementations comparable:

- Both values must be positive numbers in the same unit. Watt-hours and milliwatt-hours are not interchangeable without conversion.
- Round half up to one decimal place. Do not truncate, and do not round twice.
- A missing value stays missing. Never substitute zero, and never infer one value from the other.
- If the design figure changed between two reports, the two readings are not comparable. Report both rather than a delta.
- A reading taken well below full charge is not a full charge capacity.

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

An awake idle window is the cheapest separator: charge to full, unplug, leave the lid open, change nothing, and record the time to a ten-point drop. Repeat on another day if possible. Then repeat with the workload the user cares about. The difference is the cost of that workload.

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
