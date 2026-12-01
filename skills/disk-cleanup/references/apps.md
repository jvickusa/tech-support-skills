# App and developer storage

Identify the volume where the failing operation writes. Use the same user and shell, app version, interpreter, project and configuration as the failing task. Check active jobs before any change. Keep absolute paths, endpoints and raw output local. Apply the [classification and approval workflow](../SKILL.md) to one confirmed owner.

## Developer tools

| Tool | Read-only starting point | Keep or verify |
| --- | --- | --- |
| npm | `npm config get cache` in the affected environment | Download cache, project dependencies and npm exec cache are distinct. Preserve lockfiles and local changes. Cache verification can mutate the cache. [npm cache](https://docs.npmjs.com/cli/v11/commands/npm-cache/) |
| pip | `python -m pip cache info` using the project’s interpreter | Preserve virtual environments, installed packages and artifacts that cannot be downloaded again. [pip cache](https://pip.pypa.io/en/stable/cli/pip_cache/) |
| NuGet | `dotnet nuget locals all --list` | Global packages, HTTP cache, temporary files and plugin caches need separate decisions. Verify private-feed access and offline requirements. Review the HTTP cache alone if its owner can rebuild it. [NuGet locations](https://learn.microsoft.com/en-us/nuget/consume-packages/managing-the-global-packages-and-cache-folders) |
| Gradle | Check `GRADLE_USER_HOME` and project settings | Preserve shared caches, wrapper versions and offline dependencies. Use the installed Gradle version’s retention controls. [Gradle directory layout](https://docs.gradle.org/current/userguide/directory_layout.html) |

List required SDKs and runtimes across affected projects before considering the owning SDK manager or Xcode components UI. Preserve source, uncommitted work, local artifacts and Simulator data. Review network and rebuild cost, and retry the original build or restore after one approved action. [Xcode components](https://developer.apple.com/documentation/xcode/downloading-and-installing-additional-xcode-components) · [.NET removal guidance](https://learn.microsoft.com/en-us/dotnet/core/install/remove-runtime-sdk-versions)

For a manual action preview, match an exact npm exec cache key using `npm cache npx ls` and `npm cache npx info KEY` where supported. For pip, list wheels matching one package before considering its wheel cache. For NuGet, distinguish the HTTP cache from the global packages needed offline. For Gradle or .NET, inspect the selected project’s clean task and build outputs for custom paths, project dependencies and unique artifacts. An SDK or emulator removal needs its own dependency check and preview. [Gradle clean task](https://docs.gradle.org/current/userguide/base_plugin.html) · [.NET clean task](https://learn.microsoft.com/en-us/dotnet/core/tools/dotnet-clean) · [Android virtual devices](https://developer.android.com/studio/run/managing-avds)

## Docker

1. Check invocation flags, `DOCKER_CONTEXT`, `DOCKER_HOST` and `DOCKER_CONFIG`. `docker context show` and `docker context inspect` are local configuration checks. Confirm the actual endpoint and get approval before contacting it. If a wrapper, proxy or override leaves the destination unclear, stop. For Desktop, record backend and container mode. Locate the data through the installed product’s settings. For Engine, verify its configured root and any separate containerd store. Measure the volume holding the affected data. [Docker CLI](https://docs.docker.com/reference/cli/docker/) · [Desktop settings](https://docs.docker.com/desktop/settings-and-maintenance/settings/) · [Desktop WSL storage](https://docs.docker.com/desktop/features/wsl/)
2. Run `docker system df -v` only on the confirmed local daemon. Shared layers may remain needed. Stopped writable layers and volumes can retain unique state. Bind paths belong to their source volumes. Logs use the configured driver. Use `docker buildx du --builder BUILDER_NAME` only after verifying the exact builder and all its nodes are local. Buildx listings can contact endpoints. Keep builder and daemon totals separate. [Daemon usage](https://docs.docker.com/reference/cli/docker/system/df/) · [Builder usage](https://docs.docker.com/reference/cli/docker/buildx/du/) · [Docker logging](https://docs.docker.com/engine/logging/configure/)
3. Keep reclaimable as a daemon or builder observation. Verify exact dependencies, verified backups and recovery before proposing a supported owner action. Do not automate container or volume removal. Preserve managed disk images and avoid blanket prune, factory reset and raw compaction. Compare the same engine or builder metric and record a separate host free-space delta.

## WSL

Use `wsl --list --verbose` to confirm the distribution and whether it uses WSL 1 or 2. Check the WSL package version with `wsl --version` and the installed capabilities with `wsl --help`. For WSL 2, follow Microsoft’s read-only VHDX location lookup for the named user distro. Confirm custom or imported paths. A Docker Desktop integration or app-managed disk is a separate owner. WSL 1 does not use the WSL 2 VHDX model. [WSL disk space and location](https://learn.microsoft.com/en-us/windows/wsl/disk-space) · [WSL commands](https://learn.microsoft.com/en-us/windows/wsl/basic-commands)

In the confirmed running distro, use `df -k /` and `df -k .` from the affected project to distinguish guest filesystem from a host mount. Read the mount point and use 1,024-byte blocks. On Windows, note VHDX logical length and reported allocation where available. Keep virtual capacity, guest free, host file allocation and host volume free separate. Guest cleanup can leave space reusable inside the guest while host free space stays flat. Do not start a stopped distro without reviewing side effects. Leave unregister, raw file changes, trim and compaction outside the cleanup workflow. If a move or expansion is necessary, refer to the installed version’s documented procedure and confirm a verified backup, destination capacity and downtime.

## Game libraries

Use the launcher’s storage view. With Steam, verify source and destination in Settings → Storage before proposing a supported move. Confirm saves, mods and destination free space. Launch the moved game before removing a recovery copy. [Steam move guidance](https://help.steampowered.com/en/faqs/view/4bd4-4528-6b2e-8327)
