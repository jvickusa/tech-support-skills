"""Bounded Linux inventory, private snapshot comparison and portable volume accounting."""
import argparse
from array import array
from collections import Counter
import ctypes
from datetime import datetime, timezone
import errno
from functools import lru_cache
import hashlib
import heapq
import json
import os
import re
import stat
import sys
import time

if sys.platform.startswith("linux"):
    import fcntl


SCHEMA = 1
MAX_BYTES = 256 * 1024
MAX_ENTRIES = 250_000
MAX_RESULTS = 100
MAX_DEPTH = 64
MAX_NUMBER = 2**63 - 1
MAX_ACCOUNT_BYTES = 16 * 1024
MAX_AMOUNT = 10**24 - 1
UNITS = {"": 1, "b": 1, **{f"{p}b": 1000**i for i, p in enumerate("kmgt", 1)},
         **{f"{p}ib": 1024**i for i, p in enumerate("kmgt", 1)}}
METRICS = ("windows-storage-size-remaining", "filesystem-available", "filesystem-total-free")
OBSERVATION_KEYS = {"platform", "source", "observed_at", "volume_id", "scope_id",
                    "metric", "capacity", "free", "limitations"}
LOCAL = {"ext4"}
PROTECTED_TOP = {
    "bin", "boot", "dev", "etc", "lib", "lib32", "lib64", "libx32", "proc",
    "opt", "root", "run", "sbin", "snap", "srv", "sys", "usr", "var", "lost+found",
}
PROTECTED_NAMES = {".ssh", ".gnupg", ".aws", ".kube", ".password-store", ".snapshots", "lost+found"}
COUNTS = (
    "visited", "denied", "changed", "link", "mount", "protected", "unsupported",
    "unknown_identity", "hardlink_aliases", "capped", "discarded_findings",
)
FINDING_KEYS = {"id", "category", "logical_bytes", "allocated_bytes", "accounting", "confidence"}
ACCOUNTING = "linux-stat-blocks-512-nonexclusive"
ID_PATTERN = re.compile(r"[0-9a-f]{32}")
OMISSIONS = ("denied", "changed", "link", "mount", "protected", "unsupported", "unknown_identity", "capped")


class OpenHow(ctypes.Structure):
    _fields_ = [("flags", ctypes.c_uint64), ("mode", ctypes.c_uint64), ("resolve", ctypes.c_uint64)]


@lru_cache(maxsize=1)
def openat2():
    # openat2 is syscall 437 on the supported 64-bit ABIs.
    if os.uname().machine not in ("x86_64", "aarch64") or ctypes.sizeof(ctypes.c_void_p) != 8:
        raise Unavailable("unsupported_linux_abi")
    return ctypes.CDLL(None, use_errno=True).syscall


def pinned_child(fd, name):
    resolve_no_magiclinks = 0x02
    resolve_no_xdev = 0x01
    how = OpenHow(os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, 0, resolve_no_magiclinks | resolve_no_xdev)
    result = openat2()(437, fd, os.fsencode(name), ctypes.byref(how), ctypes.sizeof(how))
    if result < 0:
        code = ctypes.get_errno()
        if code in (errno.ENOSYS, errno.EINVAL, errno.E2BIG):
            raise Unavailable("openat2_unavailable")
        raise OSError(code, os.strerror(code))
    return result


class Unavailable(Exception):
    """A safe local scope or usable snapshot could not be established."""


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def opaque(*fields):
    return hashlib.sha256(repr(fields).encode("ascii", "backslashreplace")).hexdigest()[:32]


def mount_table():
    mounts = {}
    with open("/proc/self/mountinfo", "rb") as source:
        data = source.read(4 * 1024 * 1024 + 1)
    if len(data) > 4 * 1024 * 1024:
        raise Unavailable("mount_table_limit")
    for line in data.splitlines():
        left, right = line.split(b" - ", 1)
        fields = left.split()
        name = re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m[1], 8)]), fields[4])
        mounts[int(fields[0])] = (os.fsdecode(name), right.split()[0].decode("ascii"), fields[3])
    return mounts


def mount_id(fd):
    with open(f"/proc/self/fdinfo/{fd}", encoding="ascii") as info:
        for line in info:
            if line.startswith("mnt_id:"):
                return int(line.split()[1])
    raise Unavailable("mount_identity_unavailable")


def local_root_mount(fd, mounts):
    current = mount_id(fd)
    record = mounts.get(current)
    if record is None or record[1] not in LOCAL or record[0] != "/" or record[2] != b"/":
        raise Unavailable("unsupported_or_remote_filesystem")
    return current


def components(path):
    if not path.startswith("/") or path.startswith("//") or "\0" in path:
        raise Unavailable("absolute_local_path_required")
    parts = path.rstrip("/").split("/")[1:]
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise Unavailable("absolute_local_path_required")
    folded = [part.casefold() for part in parts]
    if (folded[0] in PROTECTED_TOP and parts[:2] != ["var", "tmp"]
            or any(part in PROTECTED_NAMES for part in folded)):
        raise Unavailable("protected_path")
    return parts


def open_local(path, mounts, *, directory):
    """Pin each component without following links or opening regular-file contents."""
    parts = components(path)
    fd = os.open("/", os.O_PATH | os.O_DIRECTORY)
    try:
        local_root_mount(fd, mounts)
        for index, part in enumerate(parts):
            ancestor = reopen(fd, os.O_RDONLY | os.O_DIRECTORY)
            try:
                require_exact_names(ancestor)
            finally:
                os.close(ancestor)
            child = pinned_child(fd, part)
            os.close(fd)
            fd = child
            metadata = os.fstat(fd)
            last = index == len(parts) - 1
            expected = stat.S_ISREG if last and not directory else stat.S_ISDIR
            if not expected(metadata.st_mode):
                raise Unavailable("unsafe_path_component")
            if index < len(parts) - 1 and metadata.st_uid not in (0, os.getuid()):
                raise Unavailable("foreign_path_component")
            if stat.S_ISDIR(metadata.st_mode) and metadata.st_mode & 0o022:
                raise Unavailable("directory_writable_by_others")
        return fd, metadata
    except BaseException:
        os.close(fd)
        raise


def reopen(fd, flags):
    return os.open(f"/proc/self/fd/{fd}", flags | os.O_CLOEXEC)


def require_exact_names(fd):
    # Linux FS_IOC_GETFLAGS and FS_CASEFOLD_FL on the supported 64-bit ABIs.
    flags = array("L", [0])
    fcntl.ioctl(fd, 0x80086601, flags)
    if flags[0] & 0x40000000:
        raise Unavailable("casefolded_directory")


def error_count(error):
    if error.errno == errno.EXDEV:
        return "mount"
    if error.errno in (errno.ENOENT, errno.ENOTDIR, errno.ESTALE):
        return "changed"
    return "denied" if error.errno in (errno.EACCES, errno.EPERM) else "unsupported"


def still_named(parent, name, metadata):
    check = pinned_child(parent, name)
    try:
        current = os.fstat(check)
        return ((current.st_dev, current.st_ino) == (metadata.st_dev, metadata.st_ino)
                and (not stat.S_ISREG(metadata.st_mode) or current.st_ctime_ns == metadata.st_ctime_ns))
    finally:
        os.close(check)


class Inventory:
    def __init__(self, device, root, deadline, entries, limit):
        self.device = device
        self.root = root
        self.deadline = deadline
        self.entries = entries
        self.limit = limit
        self.counts = dict.fromkeys(COUNTS, 0)
        self.identities = set()
        self.top = {"file": [], "directory": []}
        self.totals = [0, 0]
        self.stopped = False

    def finding(self, category, identity, logical, allocated, partial=False):
        items = self.top[category]
        item = (allocated, opaque(self.root, category, identity), logical, partial)
        if len(items) < self.limit:
            heapq.heappush(items, item)
        else:
            heapq.heappushpop(items, item)
            self.counts["discarded_findings"] += 1

    def exhausted(self):
        if self.stopped:
            return True
        if self.counts["visited"] >= self.entries or time.monotonic() >= self.deadline:
            self.counts["capped"] += 1
            self.stopped = True
        return self.stopped

    def walk(self, fd, depth=0):
        subtotal = [0, 0]
        start = os.fstat(fd)
        try:
            with os.scandir(fd) as listing:
                while not self.exhausted():
                    entry = next(listing, None)
                    if entry is None:
                        break
                    self.counts["visited"] += 1
                    if entry.name.casefold() in PROTECTED_NAMES:
                        self.counts["protected"] += 1
                        continue
                    try:
                        child = pinned_child(fd, entry.name)
                        try:
                            pinned = os.fstat(child)
                            if stat.S_ISDIR(pinned.st_mode) and not still_named(fd, entry.name, pinned):
                                self.counts["changed"] += 1
                                continue
                            logical, allocated = self.observe(child, pinned, depth)
                            subtotal[0] += logical
                            subtotal[1] += allocated
                            if not still_named(fd, entry.name, pinned):
                                self.counts["changed"] += 1
                        finally:
                            os.close(child)
                    except OSError as error:
                        self.counts[error_count(error)] += 1
                    except Unavailable:
                        self.counts["unsupported"] += 1
        except OSError as error:
            self.counts[error_count(error)] += 1
        finish = os.fstat(fd)
        if (start.st_mtime_ns, start.st_ctime_ns) != (finish.st_mtime_ns, finish.st_ctime_ns):
            self.counts["changed"] += 1
        return subtotal

    def observe(self, fd, metadata, depth):
        if metadata.st_dev != self.device:
            self.counts["mount"] += 1
            return 0, 0
        mode = metadata.st_mode
        if stat.S_ISLNK(mode):
            self.counts["link"] += 1
        elif metadata.st_uid != os.getuid():
            self.counts["protected"] += 1
        elif not metadata.st_ino:
            self.counts["unknown_identity"] += 1
        elif stat.S_ISDIR(mode):
            if metadata.st_ino in self.identities:
                self.counts["changed"] += 1
                return 0, 0
            self.identities.add(metadata.st_ino)
            if mode & 0o022:
                self.counts["protected"] += 1
                return 0, 0
            if depth >= MAX_DEPTH:
                self.counts["capped"] += 1
                return 0, 0
            omissions = self.omissions()
            directory = reopen(fd, os.O_RDONLY | os.O_DIRECTORY)
            try:
                require_exact_names(directory)
                logical, allocated = self.walk(directory, depth + 1)
            finally:
                os.close(directory)
            if depth == 0:
                self.finding("directory", metadata.st_ino, logical, allocated, omissions != self.omissions())
            return logical, allocated
        elif stat.S_ISREG(mode):
            logical = metadata.st_size
            allocated = metadata.st_blocks * 512
            if metadata.st_ino in self.identities:
                self.counts["hardlink_aliases" if metadata.st_nlink > 1 else "changed"] += 1
                return 0, 0
            self.identities.add(metadata.st_ino)
            self.totals[0] += logical
            self.totals[1] += allocated
            self.finding("file", metadata.st_ino, logical, allocated)
            # Linked files contribute to the inventory total, never to directory attribution.
            return (logical, allocated) if metadata.st_nlink == 1 else (0, 0)
        else:
            self.counts["unsupported"] += 1
        return 0, 0

    def omissions(self):
        return sum(self.counts[key] for key in OMISSIONS)

    def findings(self, partial):
        return [
            {"id": identifier, "category": category, "logical_bytes": logical,
             "allocated_bytes": allocated, "accounting": ACCOUNTING,
             "confidence": "partial" if partial or incomplete else "observed"}
            for category, items in self.top.items()
            for allocated, identifier, logical, incomplete in sorted(items, reverse=True)
        ]


def inventory(args):
    start = utc_now()
    deadline = time.monotonic() + args.seconds
    mounts = mount_table()
    root_path = os.fsdecode(args.root)
    fd, metadata = open_local(root_path, mounts, directory=True)
    directory = None
    try:
        if metadata.st_uid != os.getuid() or not metadata.st_ino:
            raise Unavailable("root_must_be_user_owned")
        volume = mount_id(fd)
        with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as source:
            boot = source.read(64).strip()
        if not re.fullmatch(r"[0-9a-f-]{36}", boot):
            raise Unavailable("boot_identity_unavailable")
        volume_key = opaque(boot, os.stat("/proc/self/ns/mnt").st_ino, volume, metadata.st_dev)
        scope = opaque(volume_key, metadata.st_ino, root_path.rstrip("/"))
        directory = reopen(fd, os.O_RDONLY | os.O_DIRECTORY)
        require_exact_names(directory)
        capacity = os.fstatvfs(directory)
        scan = Inventory(metadata.st_dev, scope, deadline, args.max_entries, args.limit)
        try:
            scan.walk(directory)
        except KeyboardInterrupt:
            scan.counts["capped"] += 1
        else:
            try:
                checked, current = open_local(root_path, mount_table(), directory=True)
                try:
                    if (current.st_dev, current.st_ino, mount_id(checked)) != (metadata.st_dev, metadata.st_ino, volume):
                        scan.counts["changed"] += 1
                finally:
                    os.close(checked)
            except (OSError, Unavailable):
                scan.counts["changed"] += 1
            capacity = os.fstatvfs(directory)
        partial = bool(scan.omissions())
        return {
            "schema_version": SCHEMA, "operation": "inventory", "tool_version": "1.0.0",
            "platform": "linux", "os_version": os.uname().release, "status": "partial" if partial else "complete",
            "started_at": start, "finished_at": utc_now(), "volume_id": volume_key, "scope_id": scope,
            "capacity_bytes": capacity.f_blocks * capacity.f_frsize,
            "free_bytes": capacity.f_bavail * capacity.f_frsize,
            "logical_bytes": scan.totals[0], "allocated_bytes": scan.totals[1],
            "accounting": ACCOUNTING, "counts": scan.counts, "omitted": scan.omissions(),
            "findings": scan.findings(partial), "estimated_recoverable_bytes": None,
        }
    finally:
        if directory is not None:
            os.close(directory)
        os.close(fd)


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Unavailable("duplicate_snapshot_key")
        result[key] = value
    return result


def read_snapshot(path):
    if not os.path.isabs(path):
        path = os.path.join(os.getcwd(), path)
    fd, metadata = open_local(path, mount_table(), directory=False)
    try:
        if (metadata.st_uid != os.getuid() or metadata.st_nlink != 1 or metadata.st_mode & 0o077
                or metadata.st_size > MAX_BYTES):
            raise Unavailable("snapshot_input_limit_or_owner")
        with os.fdopen(reopen(fd, os.O_RDONLY | os.O_NONBLOCK), "rb") as source:
            raw = source.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise Unavailable("snapshot_input_limit_or_owner")
        return validate_snapshot(json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys))
    finally:
        os.close(fd)


def bounded(value, ceiling=MAX_NUMBER):
    return type(value) is int and 0 <= value <= ceiling


def instant(value):
    if not isinstance(value, str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}\+00:00", value):
        raise Unavailable("invalid_snapshot_interval")
    return datetime.fromisoformat(value)


def valid_id(value):
    return isinstance(value, str) and ID_PATTERN.fullmatch(value) is not None


def validate_snapshot(data):
    if not isinstance(data, dict) or set(data) != {
        "schema_version", "operation", "tool_version", "platform", "os_version", "status",
        "started_at", "finished_at", "volume_id", "scope_id", "capacity_bytes", "free_bytes",
        "logical_bytes", "allocated_bytes", "accounting", "counts", "omitted", "findings",
        "estimated_recoverable_bytes",
    }:
        raise Unavailable("invalid_snapshot_fields")
    if (not bounded(data["schema_version"], SCHEMA) or data["schema_version"] != SCHEMA
            or data["operation"] != "inventory" or data["platform"] != "linux"
            or data["tool_version"] != "1.0.0" or data["accounting"] != ACCOUNTING
            or not isinstance(data["os_version"], str) or not 0 < len(data["os_version"]) <= 128
            or data["status"] not in ("complete", "partial")
            or data["estimated_recoverable_bytes"] is not None):
        raise Unavailable("invalid_snapshot_schema")
    if not all(valid_id(data[key]) for key in ("volume_id", "scope_id")):
        raise Unavailable("invalid_snapshot_identity")
    if not all(bounded(data[key]) for key in ("capacity_bytes", "free_bytes", "logical_bytes", "allocated_bytes", "omitted")):
        raise Unavailable("invalid_snapshot_size")
    if (data["free_bytes"] > data["capacity_bytes"] or not data["capacity_bytes"]
            or instant(data["finished_at"]) < instant(data["started_at"])):
        raise Unavailable("invalid_snapshot_baseline")
    counts = data["counts"]
    if (not isinstance(counts, dict) or set(counts) != set(COUNTS)
            or not all(bounded(value, 2 * MAX_ENTRIES + 2) for value in counts.values())
            or counts["visited"] > MAX_ENTRIES
            or data["omitted"] != sum(counts[key] for key in OMISSIONS)
            or bool(data["omitted"]) != (data["status"] == "partial")):
        raise Unavailable("invalid_snapshot_counts")
    findings = data["findings"]
    if not isinstance(findings, list) or len(findings) > 2 * MAX_RESULTS:
        raise Unavailable("invalid_snapshot_findings")
    ids = set()
    categories = Counter()
    for finding in findings:
        if (not isinstance(finding, dict) or set(finding) != FINDING_KEYS
                or not valid_id(finding["id"]) or finding["id"] in ids
                or finding["category"] not in ("file", "directory")
                or finding["accounting"] != ACCOUNTING
                or finding["confidence"] not in ("observed", "partial")
                or any(not bounded(finding[k], data[k]) for k in ("logical_bytes", "allocated_bytes"))):
            raise Unavailable("invalid_snapshot_finding")
        ids.add(finding["id"])
        categories[finding["category"]] += 1
    if any(count > MAX_RESULTS for count in categories.values()):
        raise Unavailable("invalid_snapshot_findings")
    return data


def compare(before, after):
    if any(before[key] != after[key] for key in ("volume_id", "scope_id", "accounting")):
        raise Unavailable("snapshot_scope_or_volume_mismatch")
    if instant(after["started_at"]) < instant(before["finished_at"]):
        raise Unavailable("snapshot_intervals_overlap_or_reversed")
    return {
        "schema_version": SCHEMA, "operation": "compare",
        "status": "partial" if "partial" in (before["status"], after["status"]) else "complete",
        "before_interval": [before["started_at"], before["finished_at"]],
        "after_interval": [after["started_at"], after["finished_at"]],
        "before_free_bytes": before["free_bytes"], "after_free_bytes": after["free_bytes"],
        "observed_free_byte_delta": after["free_bytes"] - before["free_bytes"],
        "capacity_byte_delta": after["capacity_bytes"] - before["capacity_bytes"],
        "estimated_recoverable_bytes": None,
        "limitations": ["input_origin_unverified", "other_activity_can_change_free_space",
                        "comparison_does_not_attribute_recovery"],
    }


def amount(value):
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 40:
        raise Unavailable("invalid_storage_amount")
    parts = re.fullmatch(r"([0-9]{1,24})(?:\.([0-9]{1,6}))? ?([A-Za-z]{0,3})", value.strip())
    if not parts:
        raise Unavailable("invalid_storage_amount")
    whole, fraction, unit = parts.groups()
    factor = UNITS.get(unit.lower())
    if factor is None or (fraction and factor == 1):
        raise Unavailable("invalid_storage_amount")
    fraction = fraction or ""
    scale = 10**len(fraction)
    result = (int(whole + fraction) * factor + scale // 2) // scale
    if result > MAX_AMOUNT:
        raise Unavailable("invalid_storage_amount")
    return result


def observation(data):
    if not isinstance(data, dict) or set(data) != OBSERVATION_KEYS:
        raise Unavailable("invalid_volume_observation")
    platform, metric, source = (data[key] for key in ("platform", "metric", "source"))
    if (platform not in ("windows", "linux", "macos") or metric not in METRICS
            or (metric == METRICS[0] and platform != "windows")
            or source not in ("manual", "windows-storage", "illustrative")
            or (source == "windows-storage" and (platform, metric) != ("windows", METRICS[0]))):
        raise Unavailable("invalid_volume_metric_or_source")
    if not all(isinstance(data[key], str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", data[key])
               for key in ("volume_id", "scope_id")):
        raise Unavailable("invalid_volume_or_scope_identity")
    stamp, limitations = data["observed_at"], data["limitations"]
    if not isinstance(stamp, str) or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z", stamp):
        raise Unavailable("invalid_volume_observation_time")
    if (not isinstance(limitations, list) or len(limitations) > 8
            or not all(isinstance(note, str) and re.fullmatch(r"[a-z0-9_]{1,48}", note)
                       for note in limitations)):
        raise Unavailable("invalid_volume_observation_limitations")
    capacity, free = amount(data["capacity"]), amount(data["free"])
    if capacity == 0 or (capacity is not None and free is not None and free > capacity):
        raise Unavailable("invalid_volume_counters")
    return datetime.fromisoformat(stamp[:-1] + "+00:00"), capacity, free


def account(data):
    if (not isinstance(data, dict) or set(data) != {"schema_version", "before", "after", "required", "estimate"}
            or not bounded(data["schema_version"], SCHEMA) or data["schema_version"] != SCHEMA):
        raise Unavailable("invalid_accounting_request")
    before, after = data["before"], data["after"]
    before_time, before_capacity, before_free = observation(before)
    after_capacity = after_free = None
    if after is not None:
        after_time, after_capacity, after_free = observation(after)
        if any(before[key] != after[key] for key in ("platform", "source", "metric", "volume_id", "scope_id")):
            raise Unavailable("volume_metric_scope_or_source_mismatch")
        if after_time <= before_time:
            raise Unavailable("volume_observations_out_of_order")
    required, estimate = amount(data["required"]), amount(data["estimate"])

    def as_bytes(value):
        return str(value) if value is not None else None

    def shortfall(free):
        return max(0, required - free) if free is not None and required is not None else None

    def difference(first, second):
        return second - first if first is not None and second is not None else None

    return {
        "schema_version": SCHEMA, "operation": "account", "status": "complete",
        "platform": before["platform"], "metric": before["metric"], "source": before["source"],
        "before_at": before["observed_at"], "after_at": after["observed_at"] if after is not None else None,
        "before_capacity_bytes": as_bytes(before_capacity), "after_capacity_bytes": as_bytes(after_capacity),
        "capacity_byte_delta": as_bytes(difference(before_capacity, after_capacity)),
        "before_free_bytes": as_bytes(before_free), "after_free_bytes": as_bytes(after_free),
        "required_free_bytes": as_bytes(required), "estimated_recoverable_bytes": as_bytes(estimate),
        "before_shortfall_bytes": as_bytes(shortfall(before_free)), "after_shortfall_bytes": as_bytes(shortfall(after_free)),
        "observed_free_byte_delta": as_bytes(difference(before_free, after_free)),
        "limitations": ["supplied_observation_origin_unverified", "net_change_includes_other_activity",
                        "review_capacity_changes_before_attributing_recovery"],
    }


def read_account():
    raw = sys.stdin.buffer.read(MAX_ACCOUNT_BYTES + 1)
    if len(raw) > MAX_ACCOUNT_BYTES:
        raise Unavailable("accounting_input_limit")
    return account(json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_keys))


class JsonParser(argparse.ArgumentParser):
    def error(self, message):
        raise Unavailable("invalid_arguments")


def clamp(minimum, maximum):
    return lambda value: max(minimum, min(maximum, int(value)))


def main():
    operation = None
    try:
        parser = JsonParser(description=__doc__)
        commands = parser.add_subparsers(dest="operation", required=True)
        scan = commands.add_parser("inventory")
        scan.add_argument("--root", required=True)
        scan.add_argument("--allow-pinned-scope", action="store_true", required=True,
                          help="Approve the directory object resolved at startup and its eligible descendants.")
        scan.add_argument("--limit", type=clamp(1, MAX_RESULTS), default=20)
        scan.add_argument("--seconds", type=clamp(1, 120), default=30)
        scan.add_argument("--max-entries", type=clamp(1, MAX_ENTRIES), default=50_000)
        comparison = commands.add_parser("compare")
        comparison.add_argument("--before", required=True)
        comparison.add_argument("--after", required=True)
        commands.add_parser("account", help="Compare bounded volume observations provided as JSON on stdin.")
        args = parser.parse_args()
        operation = args.operation
        if operation == "account":
            result = read_account()
        else:
            if not sys.platform.startswith("linux"):
                raise Unavailable("use_guided_native_tools_on_this_platform")
            if os.getuid() == 0 or os.geteuid() != os.getuid():
                raise Unavailable("run_as_regular_user")
            result = inventory(args) if operation == "inventory" else compare(
                read_snapshot(args.before), read_snapshot(args.after))
    except Unavailable as error:
        result = {"schema_version": SCHEMA, "operation": operation, "status": "unavailable", "reason": str(error)}
    except (OSError, ValueError, OverflowError, RecursionError, KeyboardInterrupt):
        result = {"schema_version": SCHEMA, "operation": operation, "status": "unavailable",
                  "reason": "input_unreadable_invalid_or_interrupted"}
    output = memoryview((json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii"))
    try:
        while output:
            written = os.write(sys.stdout.fileno(), output)
            if not written:
                return 2
            output = output[written:]
    except (OSError, KeyboardInterrupt):
        return 2
    return {"complete": 0, "partial": 1, "unavailable": 2}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
