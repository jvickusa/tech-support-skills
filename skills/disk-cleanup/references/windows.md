# Windows 11

Open File Explorer → This PC and record the affected drive letter and free space. Check the game's installation library or the update's requested drive. Settings → System → Storage shows the system drive. Use Advanced storage settings → Storage used on other drives for another drive. In regular PowerShell, adjust the letter and record byte values before and after.

```powershell
Get-Volume -DriveLetter C | Select-Object DriveLetter, FileSystem, Size, SizeRemaining
```

Match computer, volume identity and free-space metric. Record observation times and background activity. A drive letter can be reassigned. If the old reading is absent, record unavailable and establish a baseline for the next action. Save the operation outcome separately from the signed after-minus-before delta.

## Collect one volume baseline

From the installed disk-cleanup skill directory, after confirming the local volume with the user, run in regular Windows PowerShell with the Windows Storage module available:

```powershell
powershell.exe -NoProfile -File .\scripts\volume-baseline.ps1 -DriveLetter C
```

Substitute the one approved drive letter without a colon. This uses the Storage provider’s partition and volume metadata. It accepts only a recognized fixed partition-backed volume and requires a matching letter, volume GUID and filesystem. It emits UTC time, an opaque volume identity, whole-volume capacity and `SizeRemaining` counters in bytes, and limitations. It does not measure caller quota or scan files. The lookup is non-atomic. Keep the identity and raw output local. If the command returns unavailable or local policy prevents execution, use the manual view and record its metric. Do not elevate or change execution policy. Repeat the collection for a follow-up only after verifying the same computer and volume. [Get-Partition](https://learn.microsoft.com/en-us/powershell/module/storage/get-partition) · [Get-Volume](https://learn.microsoft.com/en-us/powershell/module/storage/get-volume)

## Classify the owner

- **Recognized personal folder.** Sort its immediate files by Size in Explorer’s Details view. Check an individual local file’s Properties for Size and Size on disk. Skip junctions, other reparse points, online-only placeholders, denied locations and other users. Report omissions. Do not open files just to obtain allocation.
- **AppData.** Inspect one recognized owner as the affected user. Explorer can open `%LOCALAPPDATA%` or `%APPDATA%`. LocalLow normally lives under `%USERPROFILE%\AppData\LocalLow`. Locations can vary. Local, LocalLow and Roaming are Windows folder roles, not deletion criteria. Classify a cache as known-regenerable only when the app confirms its purpose and the data can be rebuilt. Treat settings, saves, offline assets, credentials and databases as app-managed or personal-review. Leave ambiguous package IDs and Temp contents unknown. Use the app’s own documented controls. [Windows known folders](https://learn.microsoft.com/en-us/windows/win32/shell/knownfolderid)
- **Windows-managed storage.** Preview Settings → System → Storage → Cleanup recommendations individually. Review Downloads and Recycle Bin separately. Removing Previous Windows installation(s) ends that rollback option. Storage Sense runs on the system drive and can change retention and offline access. Preserve WinSxS, restore points, recovery partitions and paging files.
- **Windows Update.** Read the specific internal-space requirement in Settings → Windows Update. Use Fix issues when offered. Check the supported external-storage option and remaining internal requirement. Back up important files and leave the selected device connected until the update completes. Retry the original update when the drive has enough room. [Windows Update storage](https://support.microsoft.com/en-us/windows/deployment/updates-lifecycle/free-up-space-for-windows-updates)
- **OneDrive.** Confirm the account, the current cloud copy, completed sync and no offline need. Review per-item **Free up space** and use the existing approval workflow. Verify the blue cloud status and the same local drive’s free space. Delete can propagate across devices. Online-only files already use little local space. Stop on a sync error, an unverified copy or a missing control. [OneDrive Files On-Demand](https://learn.microsoft.com/en-us/onedrive/files-on-demand-windows)
- **Docker, WSL and developer caches.** Use the [app and developer reference](apps.md) to confirm the owner and separate host from guest readings.

## Reconcile and verify

Logical length includes sparse holes and can include multiple names for one file. Reported allocation describes the tool’s scope and policy. Deduplicate only with verified volume and file identities. Never sum parent and child totals, or measurements across mount points. Record omitted streams, inaccessible files and metadata as limits. Total free and caller-available free can differ under quotas. Treat the residual as unreconciled when metrics or coverage differ. [Sparse files](https://learn.microsoft.com/en-us/windows/win32/fileio/sparse-files) · [Hard links and junctions](https://learn.microsoft.com/en-us/windows/win32/fileio/hard-links-and-junctions) · [Volume free space semantics](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getdiskfreespaceexw)

If a removed file yielded little space, check its original volume, Recycle Bin retention, same-volume moves, hard links, app errors and concurrent writes. Windows sharing modes can block deletion or leave it pending. Stop on partial failure or uncertain ownership. Keep any missing readings unavailable. Use the [same-volume worksheet fields](report.md) with the report template. [Windows deletion and sharing](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-deletefilew)

Use Storage and app views for guided inspection. Native recursive NTFS inventory is unavailable in this package. Attribute checks alone cannot pin every path component.

[Storage cleanup](https://support.microsoft.com/en-gb/windows/experience/storage-filemanagement/free-up-drive-space-in-windows) · [Storage Sense](https://support.microsoft.com/en-us/windows/experience/storage-filemanagement/manage-drive-space-with-storage-sense) · [Get-Volume](https://learn.microsoft.com/en-us/powershell/module/storage/get-volume)
