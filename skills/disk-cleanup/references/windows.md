# Windows 11

Open File Explorer → This PC and record the affected drive letter and free space. Check the game's installation library or the update's requested drive. Settings → System → Storage shows the system drive. Use Advanced storage settings → Storage used on other drives for another drive. In regular PowerShell, adjust the letter and record byte values before and after.

```powershell
Get-Volume -DriveLetter C | Select-Object DriveLetter, FileSystem, Size, SizeRemaining
```

In Storage → Cleanup recommendations, preview individually. Review Downloads and Recycle Bin separately. Removing Previous Windows installation(s) ends that rollback option. Storage Sense runs on the system drive and can change retention and offline access. If Windows Update offers external storage, check its remaining internal-space requirement. Keep WinSxS, recovery partitions, page files and unknown AppData under OS or app management.

For a verified synced OneDrive copy that can be online-only, review **Free up space**. Deleting a synced item can propagate to other devices. Skip junctions, offline placeholders and other reparse points during inspection. Use guided Storage and app views. This package has no Windows recursive walker because attribute checks alone cannot pin every path component.

[Storage cleanup](https://support.microsoft.com/en-gb/windows/experience/storage-filemanagement/free-up-drive-space-in-windows) · [Storage Sense](https://support.microsoft.com/en-us/windows/experience/storage-filemanagement/manage-drive-space-with-storage-sense) · [Windows Update space](https://support.microsoft.com/en-us/windows/deployment/updates-lifecycle/free-up-space-for-windows-updates) · [Get-Volume](https://learn.microsoft.com/en-us/powershell/module/storage/get-volume) · [OneDrive Files On-Demand](https://learn.microsoft.com/en-us/onedrive/files-on-demand-windows)
