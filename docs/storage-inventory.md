# Storage inventory follow-up

## P1 Windows 11 NTFS

Start with Get-Volume and the Windows Storage interface. Evaluate bounded enumeration of an explicitly selected local directory with a native handle-based prototype. Compare GetFileInformationByHandleEx directory records, FileIdInfo for same-volume identity, FileStandardInfo for logical and allocated sizes, and FileAttributeTagInfo for reparse tag detection. Directory listing and metadata queries still disclose names and can cross scope or hydrate cloud data. Reject remote and device namespaces, reparse components and entries, cloud placeholders, different volumes and unknown identities. Prove safe parent-relative traversal and replacement behavior before considering release. Path-string checks alone cannot establish that guarantee.

Use disposable NTFS fixtures for junctions, cloud placeholders, hard links, sparse and compressed files, denied access, replaced entries and time limits. Keep private labels local, report omissions and unknown allocation, and never equate allocation with recoverable space. Keep the guided workflow when safe traversal is unavailable. Destructive actions have separate approval and recovery requirements. This opportunity is read-only.

[Microsoft handle information](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-getfileinformationbyhandleex) · [Microsoft reparse tags](https://learn.microsoft.com/en-us/windows/win32/fileio/reparse-point-tags)

## P2 macOS APFS

Compare Disk Utility and Foundation volume capacity resource keys before prototyping any indexed directory totals. Validate a bounded local directory-handle traversal against symlinks, nested volumes, File Provider placeholders and TCC restrictions. Require APFS fixture evidence for sparse files and shared or snapshot-retained data. Document the difference between availability, reported file allocation and exclusive recovery. Keep ordinary permissions and return partial coverage when metadata is inaccessible.

[Apple Disk Utility readings](https://support.apple.com/guide/disk-utility/get-detailed-information-about-a-disk-dskutl1005/mac) · [Apple Foundation volume resource keys](https://developer.apple.com/documentation/foundation/urlresourcekey/volumeavailablecapacitykey)
