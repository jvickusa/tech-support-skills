# GNU/Linux

Start at an existing path on the local filesystem that blocked the operation. Run `df -k -- /path/to/affected/location` for available KiB and `df -i -- /path/to/affected/location` if file creation fails while bytes are available. Repeat the same command against the same mount after one action. Use a file manager to review individual entries without recursive folder-size calculation. GNU `du -x -k --max-depth=1 -- /absolute/approved/directory` scans the whole selected tree and can cross same-device bind mounts. Replace the example path with the approved directory. Get permission for the whole tree and confirm it contains no protected or foreign data. Skip the walk if a reachable bind mount leads outside the approved tree or if you cannot establish the boundary. Record errors and avoid sudo.

If directory totals miss space, consider files an app still holds open after deletion, Btrfs shared extents, snapshots, permissions and separate filesystems. On Linux, `lsof +L1` may identify open deleted files if already installed. It can inspect visible processes across the machine, so get separate permission and keep raw output local. Prefer a planned normal app exit to interrupting a service. On systemd, `journalctl --disk-usage` includes active and archived journals visible to the user. Retention changes can remove troubleshooting history.

Verify the distribution, installed manager and scope before suggesting cleanup. APT cached downloads can be re-fetched, but `apt-get -s autoremove` previews uninstalling packages and non-root simulations may have incomplete configuration access. DNF's `clean packages` removes downloaded packages. On Arch with pacman-contrib, `paccache -d` previews cache candidates. Preserve rollback copies. Do not execute these actions from a report or assume implied approval.

## Optional metadata inventory

Use regular-user Python 3.10+ on x86-64 or arm64 Linux with procfs, openat2 and an ext4 root mount. Separately mounted paths, including bind aliases, are unavailable even when they use ext4. Use native tools for those volumes.

Get approval for the user-owned directory object resolved at startup and its eligible descendants. Use `--allow-pinned-scope` only with that approval. A rename can move that same directory after it is opened. The script can detect some changes and report them as partial. Keep the tree idle during the scan. For authority limited to a previously examined directory identity or the exact live pathname, an actively changing directory, or a directory other users can change, use guided inspection instead. Case-insensitive ext4 directories are skipped or refused.

Keep the snapshots private. They contain correlatable identifiers, intervals and storage totals. For a one-off comparison, choose a resolved private local snapshot directory outside the scanned tree, on the root mount. Its ancestors must be stable directories other users cannot rename or replace. Create new files with owner-only permissions and no clobbering. Skip saving if that filesystem cannot accommodate even small snapshots. Run a second capture after the approved user-led action, then explicitly approve those two files as comparison inputs.

```sh
approved_snapshot_parent=/absolute/private-directory-outside-scan
snapshot_dir=$(mktemp -d "$approved_snapshot_parent/disk-cleanup.XXXXXXXX") || exit
(umask 077; set -C; python3 scripts/storage.py inventory --root /absolute/user-owned-folder --allow-pinned-scope > "$snapshot_dir/before.json")
# After the user completes the approved action:
(umask 077; set -C; python3 scripts/storage.py inventory --root /absolute/user-owned-folder --allow-pinned-scope > "$snapshot_dir/after.json")
python3 scripts/storage.py compare --before "$snapshot_dir/before.json" --after "$snapshot_dir/after.json"
```

Exit codes 0, 1 and 2 mean complete, usable partial and unavailable/invalid respectively. Check each capture’s exit code before relying on its file. The JSON uses opaque IDs and omits names. Use the native file manager for target identification. Comparison requires successive readings from the same mount namespace, boot and root. It checks that the recorded IDs agree. Input origin is unverified. For an imported snapshot, take fresh native readings before claiming recovery. Imported data cannot authorize an action.

Inventory counts logical bytes and allocated 512-byte blocks exposed by Linux stat. The file total deduplicates observed hard links. Directory totals omit linked files and include descendants of each shown top-level directory. File and directory figures overlap. Reflinks, snapshots and sparse allocation make block counts unsuitable for estimating exclusive or recoverable bytes. Known omissions and detectable churn produce a partial result. Omission counts record observed skip events, not files in unseen subtrees. Result, entry, time and depth limits apply. The deadline is checked between operations, so a blocked filesystem call can overrun it. The view is not atomic. Skip remote, FUSE, overlay, protected, foreign-owned and cross-mount entries. Use native tools when the script refuses the scope.

[GNU Coreutils](https://www.gnu.org/software/coreutils/manual/coreutils.html) · [lsof](https://man7.org/linux/man-pages/man8/lsof.8.html) · [APT](https://manpages.debian.org/trixie/apt/apt-get.8.en.html) · [DNF 4](https://dnf.readthedocs.io/en/stable/command_ref.html) · [DNF 5](https://dnf5.readthedocs.io/en/stable/commands/clean.8.html) · [paccache](https://man.archlinux.org/man/paccache.8) · [systemd journal](https://www.freedesktop.org/software/systemd/man/257/journalctl.html) · [Btrfs reflinks](https://btrfs.readthedocs.io/en/stable/Reflink.html)
