# First checks on Windows 11

1. Press **Ctrl + Shift + Esc** before making changes. On **Processes**, sort by CPU, Memory or Disk when the symptom occurs. On **Performance**, open the relevant resource for more detail.
2. Choose one action with a clear end. Time it and note what else is active. Capture a settled observation for context, the slow task, and recovery. A normal run of the same task is a closer comparison than idle. Keep the input, app state and power source comparable. If the task will not repeat or Task Manager will not open, record the approximate time, duration, and what still responded.
3. For low overall CPU, right-click the **Performance → CPU** graph and choose **Change graph to → Logical processors**. Check whether a logical processor stays busy during the delay. For a laptop that slows only on battery, compare the same task with its usual supported charger and record the power source.
4. For a delay at startup, time sign-in to usable desktop and then app launch to ready. **Task Manager → Startup apps** lists apps and their reported startup impact. An app can appear there without explaining the observed delay. For a recent regression, record **Settings → Windows Update → Update history** entries and dates. Leave settings in place while gathering evidence.

For an unexpected restart, stop screen, app crash or hang, switch to the [incident timeline](incidents.md). It also covers explicit startup milestones, after-update comparisons and sleep/wake uncertainty.

If the companion skill is absent, compare these cases manually:

- **Game only.** Repeat the same scene and look at frame times and the game's latency indicators separately. Keep game settings fixed.
- **Online only.** Compare a local task, another online app, and another device on the same connection.
- **An install runs out of space.** Check the drive named by the install in **File Explorer → This PC**. Windows Storage can show categories on that drive. Leave files alone during inspection.

Use the [Microsoft performance guide](https://support.microsoft.com/en-us/windows/experience/performance-optimization/tips-to-improve-pc-performance-in-windows) for Task Manager, [Microsoft's logical processor view](https://learn.microsoft.com/en-us/troubleshoot/windows-server/support-tools/support-tools-task-manager) for CPU graph options, and [Windows Update FAQ](https://support.microsoft.com/en-us/windows/deployment/updates-lifecycle/windows-update-faq) for update history. These references include procedures for other tasks. Apply only the read-only steps here.
