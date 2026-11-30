"""What one Cloud API process measures about itself, in memory, for the Service health page.

The staff console's Service health page (`admin.service_health`) answers, for the last hour and
day: how much memory each API process uses, how often the API restarted, how long requests take
by route group, which routes are slow, how many requests failed, and how the upload check queue
is doing. This module keeps those numbers; `service_health_flush` writes them to the database
once a minute; `admin.service_health` reads them back.

**Cheap on purpose.** A request costs one clock read, one lock and a few dictionary updates
(`Recorder.request`), measured at a few microseconds (tests/test_cloud_service_health.py). Nothing
here touches the database or a file on the request path. Counts are kept per minute and merged
into the hour when the minute is written, so the page reads 60 rows for an hour and 24 for a day.

**Latency** is the time to the response's first byte, so an event stream counts the time to open
it, not how long it stayed open. Percentiles come from a fixed histogram (`BOUNDS_MS`), which
merges across minutes and processes; the page interpolates inside the bucket.

**Route groups** are the first path segment after `/api/` of the route template (`uploads`,
`admin`, `rooms`); the upload check (`POST /api/uploads/{session_id}/complete`) is its own group,
`upload checks`, because it waits for the check queue by design. Routes are templates, never a
URL with ids in it.

**Memory** is sampled every few seconds by the flush thread: the container's working set (the
cgroup's usage less its inactive file cache, which is what an out-of-memory kill counts, upload
check children included) when the process runs in a container, else the process's resident size.
The limit is `SELECTA_MEMORY_LIMIT_MB`, else the cgroup's limit, else 512 MB.
"""

from __future__ import annotations

import bisect
import os
import socket
import threading
import time
from collections.abc import Mapping
from typing import Any

FLAG = "admin.service_health"
MEMORY_LIMIT_ENV = "SELECTA_MEMORY_LIMIT_MB"
DEFAULT_MEMORY_LIMIT_MB = 512
# Upper bounds of the latency histogram, in milliseconds; one more bucket holds everything slower.
BOUNDS_MS = (10, 25, 50, 100, 250, 500, 1_000, 2_500, 5_000, 10_000, 20_000, 60_000)
SLOW_MS = 5_000
VERY_SLOW_MS = 20_000
UPLOAD_CHECK_GROUP = "upload checks"
UPLOAD_CHECK_ROUTE = "POST /api/uploads/{session_id}/complete"
MAX_SLOW_ROUTES = 60
MAX_MINUTES_HELD = 240
MINUTE = 60
HOUR = 3_600


def group_of(route: str) -> str:
    """The route group of `METHOD /api/<group>/...`."""
    if route == UPLOAD_CHECK_ROUTE:
        return UPLOAD_CHECK_GROUP
    method, _, path = route.partition(" ")
    if method == "OPTIONS":
        return "preflight"
    parts = path.split("/")
    if len(parts) < 3 or parts[1] != "api" or not parts[2]:
        return "unmatched"
    return parts[2]


def empty_group() -> dict[str, Any]:
    return {"n": 0, "e": 0, "s5": 0, "s20": 0, "max": 0.0, "sum": 0.0,
            "h": [0] * (len(BOUNDS_MS) + 1)}


def empty_bucket() -> dict[str, Any]:
    return {"g": {}, "slow": {},
            "mem": {"ws_max": None, "rss_max": None, "ws_last": None, "rss_last": None},
            "chk": {"waiting_max": 0, "running_max": 0, "waits": 0, "wait_sum": 0.0,
                    "wait_max": 0.0, "busy": 0, "done": 0}}


def _bigger(a: float | None, b: float | None) -> float | None:
    if a is None:
        return b
    if b is None:
        return a
    return max(a, b)


def add_group(mine: dict[str, Any], numbers: Mapping[str, Any]) -> dict[str, Any]:
    """Add one route group's numbers to another's, in place."""
    for key in ("n", "e", "s5", "s20"):
        mine[key] += int(numbers.get(key, 0))
    mine["sum"] += float(numbers.get("sum", 0.0))
    mine["max"] = max(mine["max"], float(numbers.get("max", 0.0)))
    theirs = list(numbers.get("h") or [])
    for index in range(min(len(mine["h"]), len(theirs))):
        mine["h"][index] += int(theirs[index])
    return mine


def merge(into: dict[str, Any], other: Mapping[str, Any]) -> dict[str, Any]:
    """Add `other` (a bucket, later in time) to `into`, in place, and return `into`."""
    for name, numbers in (other.get("g") or {}).items():
        add_group(into["g"].setdefault(name, empty_group()), numbers)
    for route, (over5, over20) in (other.get("slow") or {}).items():
        kept = into["slow"].get(route)
        if kept is None and len(into["slow"]) >= MAX_SLOW_ROUTES:
            route, kept = "other routes", into["slow"].get("other routes")
        kept = kept or [0, 0]
        into["slow"][route] = [kept[0] + int(over5), kept[1] + int(over20)]
    memory, theirs_memory = into["mem"], other.get("mem") or {}
    for key in ("ws_max", "rss_max"):
        memory[key] = _bigger(memory.get(key), theirs_memory.get(key))
    for key in ("ws_last", "rss_last"):
        if theirs_memory.get(key) is not None:
            memory[key] = theirs_memory[key]
    checks, theirs_checks = into["chk"], other.get("chk") or {}
    for key in ("waits", "busy", "done"):
        checks[key] += int(theirs_checks.get(key, 0))
    checks["wait_sum"] += float(theirs_checks.get("wait_sum", 0.0))
    for key in ("waiting_max", "running_max", "wait_max"):
        checks[key] = max(checks[key], theirs_checks.get(key, 0) or 0)
    return into


def percentile(histogram: list[int], share: float) -> float | None:
    """The `share` (0 to 1) percentile in milliseconds, interpolated inside its bucket. None when
    the histogram is empty. The overflow bucket answers its lower bound (60 s or more)."""
    total = sum(histogram)
    if total <= 0:
        return None
    wanted = share * total
    seen = 0.0
    for index, count in enumerate(histogram):
        if count and seen + count >= wanted:
            low = 0.0 if index == 0 else float(BOUNDS_MS[index - 1])
            if index >= len(BOUNDS_MS):
                return low
            high = float(BOUNDS_MS[index])
            return low + (high - low) * max(0.0, min(1.0, (wanted - seen) / count))
        seen += count
    return float(BOUNDS_MS[-1])


class Recorder:
    """This process's counts, per minute, until the flush writes them (module notes)."""

    def __init__(self, clock=time.time) -> None:
        self.clock = clock
        self._lock = threading.Lock()
        self._minutes: dict[int, dict[str, Any]] = {}
        # Minutes already written and forgotten, merged per hour, so the hour row stays whole.
        self._hours_done: dict[int, dict[str, Any]] = {}
        self.checks_waiting = 0
        self.checks_running = 0

    def _minute(self, now: float) -> dict[str, Any]:
        start = int(now // MINUTE) * MINUTE
        bucket = self._minutes.get(start)
        if bucket is None:
            if len(self._minutes) >= MAX_MINUTES_HELD:  # the database has been away for hours
                del self._minutes[min(self._minutes)]
            bucket = self._minutes[start] = empty_bucket()
        return bucket

    def request(self, route: str, status: int, seconds: float) -> None:
        """One request answered: `route` is `METHOD /template`, `seconds` to its first byte."""
        ms = seconds * 1000.0
        group = group_of(route)
        with self._lock:
            bucket = self._minute(self.clock())
            numbers = bucket["g"].get(group)
            if numbers is None:
                numbers = bucket["g"][group] = empty_group()
            numbers["n"] += 1
            numbers["sum"] += ms
            if ms > numbers["max"]:
                numbers["max"] = ms
            numbers["h"][bisect.bisect_left(BOUNDS_MS, ms)] += 1
            if status >= 500:
                numbers["e"] += 1
            if ms >= SLOW_MS:
                numbers["s5"] += 1
                very = ms >= VERY_SLOW_MS
                if very:
                    numbers["s20"] += 1
                slow = bucket["slow"]
                key = route if route in slow or len(slow) < MAX_SLOW_ROUTES else "other routes"
                kept = slow.get(key) or [0, 0]
                slow[key] = [kept[0] + 1, kept[1] + (1 if very else 0)]

    # --- the upload check queue (storage.sandbox.check_slot) -----------------------------------

    def check_waiting(self) -> float:
        """A check started waiting for its turn; returns when, for `check_waited`."""
        with self._lock:
            self.checks_waiting += 1
            bucket = self._minute(self.clock())
            bucket["chk"]["waiting_max"] = max(bucket["chk"]["waiting_max"], self.checks_waiting)
        return time.monotonic()

    def check_waited(self, began: float, got_turn: bool) -> None:
        waited = max(0.0, time.monotonic() - began)
        with self._lock:
            self.checks_waiting = max(0, self.checks_waiting - 1)
            checks = self._minute(self.clock())["chk"]
            checks["waits"] += 1
            checks["wait_sum"] += waited
            checks["wait_max"] = max(checks["wait_max"], waited)
            if not got_turn:
                checks["busy"] += 1
            else:
                self.checks_running += 1
                checks["running_max"] = max(checks["running_max"], self.checks_running)

    def check_done(self) -> None:
        with self._lock:
            self.checks_running = max(0, self.checks_running - 1)
            self._minute(self.clock())["chk"]["done"] += 1

    # --- memory, sampled by the flush thread --------------------------------------------------

    def memory(self, working_set: int | None, rss: int | None) -> None:
        with self._lock:
            memory = self._minute(self.clock())["mem"]
            memory["ws_max"] = _bigger(memory["ws_max"], working_set)
            memory["rss_max"] = _bigger(memory["rss_max"], rss)
            memory["ws_last"], memory["rss_last"] = working_set, rss

    # --- the flush ----------------------------------------------------------------------------

    def rows(self) -> list[tuple[int, int, dict[str, Any]]]:
        """Every bucket to write now, as (span, start, data): each minute held in memory, and
        each hour those minutes belong to, whole (minutes forgotten earlier included)."""
        with self._lock:
            minutes = {start: _copy(data) for start, data in self._minutes.items()}
            hours = {start: _copy(data) for start, data in self._hours_done.items()}
        out: list[tuple[int, int, dict[str, Any]]] = []
        for start in sorted(minutes):
            out.append((MINUTE, start, minutes[start]))
            hour = start - start % HOUR
            merge(hours.setdefault(hour, empty_bucket()), minutes[start])
        out += [(HOUR, start, data) for start, data in sorted(hours.items())]
        return out

    def written(self, now: float) -> None:
        """The rows from `rows()` reached the database: forget finished minutes (keeping them
        in their hour) and finished hours."""
        current_minute = int(now // MINUTE) * MINUTE
        current_hour = current_minute - current_minute % HOUR
        with self._lock:
            for start in [s for s in self._minutes if s < current_minute]:
                data = self._minutes.pop(start)
                hour = start - start % HOUR
                if hour >= current_hour:
                    merge(self._hours_done.setdefault(hour, empty_bucket()), data)
            for hour in [h for h in self._hours_done if h < current_hour]:
                del self._hours_done[hour]

    def gauges(self) -> dict[str, Any]:
        with self._lock:
            return {"checks_waiting": self.checks_waiting, "checks_running": self.checks_running}

    def reset(self) -> None:
        """For tests: forget everything."""
        with self._lock:
            self._minutes.clear()
            self._hours_done.clear()
            self.checks_waiting = self.checks_running = 0


def _copy(data: Mapping[str, Any]) -> dict[str, Any]:
    return merge(empty_bucket(), data)


RECORDER = Recorder()
"""This process's recorder. One per process: processes, not apps, run out of memory."""


# --- the process and its memory ---------------------------------------------------------------


def host_name() -> str:
    """Which instance this is: Render's instance id when it gives one, else the host name."""
    found = os.environ.get("RENDER_INSTANCE_ID", "").strip() or socket.gethostname()
    return found[:128] or "unknown"


def _read_int(path: str) -> int | None:
    try:
        with open(path, encoding="ascii") as handle:
            text = handle.read().strip()
    except OSError:
        return None
    return int(text) if text.isdigit() else None


def _stat_value(path: str, name: str) -> int:
    try:
        with open(path, encoding="ascii") as handle:
            for line in handle:
                key, _, value = line.partition(" ")
                if key == name and value.strip().isdigit():
                    return int(value)
    except OSError:
        pass
    return 0


def container_memory() -> int | None:
    """The container's working set in bytes (cgroup v2, then v1), or None outside one."""
    used = _read_int("/sys/fs/cgroup/memory.current")
    if used is not None:
        return max(0, used - _stat_value("/sys/fs/cgroup/memory.stat", "inactive_file"))
    used = _read_int("/sys/fs/cgroup/memory/memory.usage_in_bytes")
    if used is not None:
        inactive = _stat_value("/sys/fs/cgroup/memory/memory.stat", "total_inactive_file")
        return max(0, used - inactive)
    return None


def process_memory() -> int | None:
    """This process's resident size in bytes, or None where it can't be read cheaply."""
    try:
        with open("/proc/self/statm", encoding="ascii") as handle:
            pages = int(handle.read().split()[1])
        return pages * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError, AttributeError):
        pass
    if os.name == "nt":
        return _windows_working_set()
    return None


def _windows_working_set() -> int | None:
    try:
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t),
                        ("PeakPagefileUsage", ctypes.c_size_t)]

        counters = Counters()
        counters.cb = ctypes.sizeof(Counters)
        process = ctypes.windll.kernel32.GetCurrentProcess()
        if not ctypes.windll.psapi.GetProcessMemoryInfo(process, ctypes.byref(counters),
                                                        counters.cb):
            return None
        return int(counters.WorkingSetSize)
    except Exception:  # noqa: BLE001 - a missing API means "unknown", never a failure
        return None


def memory_limit() -> tuple[int, str]:
    """The instance's memory limit in bytes and where it came from."""
    raw = os.environ.get(MEMORY_LIMIT_ENV, "").strip()
    try:
        megabytes = float(raw) if raw else 0.0
    except ValueError:
        megabytes = 0.0
    if megabytes > 0:
        return int(megabytes * 1024 * 1024), MEMORY_LIMIT_ENV
    for path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        found = _read_int(path)
        if found is not None and 0 < found < (1 << 50):
            return found, "the container's limit"
    return DEFAULT_MEMORY_LIMIT_MB * 1024 * 1024, "the default (512 MB)"


def sample_memory(recorder: Recorder = RECORDER) -> tuple[int | None, int | None]:
    """Read memory now and note it on the recorder. Returns (working set, resident size)."""
    rss = process_memory()
    working_set = container_memory()
    recorder.memory(working_set if working_set is not None else rss, rss)
    return working_set if working_set is not None else rss, rss


def enabled() -> bool:
    from selecta import flags

    try:
        return flags.on(FLAG)
    except KeyError:
        return False


__all__ = [
    "BOUNDS_MS", "FLAG", "HOUR", "MEMORY_LIMIT_ENV", "MINUTE", "RECORDER", "Recorder",
    "SLOW_MS", "UPLOAD_CHECK_GROUP", "UPLOAD_CHECK_ROUTE", "VERY_SLOW_MS", "add_group",
    "container_memory",
    "empty_bucket", "empty_group", "enabled", "group_of", "host_name", "memory_limit", "merge",
    "percentile", "process_memory", "sample_memory",
]
