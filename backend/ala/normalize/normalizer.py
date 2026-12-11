"""Streaming normalization of parsed entries.

* timestamps → ``ts_ns`` (year inferred when the log has none, New Year rollover handled),
* clock jumps (RTC set after boot, NTP/GPS sync) detected,
* boot segmentation (several boots in one log),
* PID → process name, learnt from ActivityManager/AndroidRuntime/lmkd/debuggerd lines.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from ala.model import BootSegment, ClockJump, ClockKind, LogBuffer, LogEntry
from ala.timefmt import NS_PER_S, wall_to_ns

BACKWARD_TOLERANCE_NS = 5 * NS_PER_S
FORWARD_JUMP_NS = 3600 * NS_PER_S
# A boot marker seen after this many entries without any marker means the log started
# mid-run and the device rebooted.
MID_RUN_ENTRIES = 50
# Wall-clock stamps before this are from a clock not yet set (RTC reset to 1970/2000): they
# are kept on the entries but not used for the session's time range.
RTC_UNSET_BEFORE_NS = 1_262_304_000 * NS_PER_S  # 2010-01-01

_WALL = re.compile(r"(?:(\d{4})-)?(\d\d)-(\d\d) (\d\d):(\d\d):(\d\d)\.(\d+)")
_SECONDS = re.compile(r"(\d+)\.(\d+)")

# tag -> [(message prefix, stage)]; stages grow during a single boot.
_BOOT_MARKERS: dict[str, list[tuple[str, int]]] = {
    "init": [("init first stage started", 0), ("init second stage started", 1)],
    "boot_progress_start": [("", 2)],
    "boot_progress_preload_start": [("", 3)],
    "boot_progress_system_run": [("", 4)],
    "boot_progress_ams_ready": [("", 5)],
    "boot_progress_enable_screen": [("", 6)],
}
STAGE_ENABLE_SCREEN = 6
STAGE_PROGRESS_START = 2
# A real boot reaches boot_progress_start within a minute or two of the kernel start.
SOFT_RESTART_MS = 180_000
STAGE_KERNEL = -1  # "Linux version ..." from the kernel buffer, before init
# "logcat -b all" prints the kernel buffer after main/system/events, so the boot's own
# "init first stage" line can come later in the file but a few seconds *before* the first
# lines of the segment. Such a marker from the kernel buffer opens the same boot, not a new
# one. Markers from other buffers always open a new boot (a reboot whose clock came up a
# little behind the previous one must still be seen).
BOOT_PREFIX_NS = 5 * 60 * 1_000_000_000

_PID_PATTERNS: dict[str, list[tuple[re.Pattern[str], int, int]]] = {
    # tag: [(pattern, pid group, name group)]
    "ActivityManager": [
        (re.compile(r"Start proc (\d+):([^\s/]+)"), 1, 2),
        (re.compile(r"Process (\S+) \(pid (\d+)\) has died"), 2, 1),
    ],
    "am_proc_start": [(re.compile(r"\[\d+,(\d+),\d+,([^,\]]+)"), 1, 2)],
    "AndroidRuntime": [(re.compile(r"Process: ([^,\s]+), PID: (\d+)"), 2, 1)],
    "lowmemorykiller": [(re.compile(r"Kill(?:ing)? '([^']+)' \((\d+)\)"), 2, 1)],
    "lmkd": [(re.compile(r"Kill(?:ing)? '([^']+)' \((\d+)\)"), 2, 1)],
    "DEBUG": [(re.compile(r"pid: (\d+), tid: \d+, name: .*?>>> (\S+) <<<"), 1, 2)],
}


class Normalizer:
    def __init__(self, *, year: int | None = None) -> None:
        self.forced_year = year
        self.clock: ClockKind | None = None
        self.boots: list[BootSegment] = []
        self.clock_jumps: list[ClockJump] = []
        self.pid_names: dict[tuple[int, int], str] = {}
        self.start_ts_ns: int | None = None
        self.end_ts_ns: int | None = None
        self.entry_count = 0

        self._year: int | None = year
        self._last_md: tuple[int, int] | None = None
        self._ref_date: tuple[int, int, int] | None = None
        self._prev_ts: int | None = None
        self._ts_cache: tuple[str, int | None] = ("", None)
        self._first_ts: dict[int, int] = {}  # boot id -> time of its first timed line (file order)

    # -- files ---------------------------------------------------------------------------

    def start_file(self, mtime: float | None, reference: datetime | None = None) -> None:
        """Called before each input. The first file anchors year inference: ``reference``
        (e.g. the bugreport's dumpstate time) if given, else the file's mtime."""
        if self._ref_date is None:
            if reference is not None:
                when = reference
            elif mtime is not None:
                when = datetime.fromtimestamp(mtime, UTC)
            else:
                when = datetime.now(UTC)
            self._ref_date = (when.year, when.month, when.day)

    # -- entries -------------------------------------------------------------------------

    def process(self, e: LogEntry) -> None:
        self.entry_count += 1
        ts = self._timestamp(e.ts_raw) if e.ts_raw else None
        e.ts_ns = ts

        jumped_back = False
        if ts is not None:
            prev = self._prev_ts
            if prev is not None:
                delta = ts - prev
                if delta < -BACKWARD_TOLERANCE_NS or delta > FORWARD_JUMP_NS:
                    self.clock_jumps.append(ClockJump(e.source_file, e.line_no, prev, ts))
                    jumped_back = delta < 0
            self._prev_ts = ts
            if self.clock is not ClockKind.WALL or ts >= RTC_UNSET_BEFORE_NS:
                if self.start_ts_ns is None or ts < self.start_ts_ns:
                    self.start_ts_ns = ts
                if self.end_ts_ns is None or ts > self.end_ts_ns:
                    self.end_ts_ns = ts

        boot = self._boot_for(e, jumped_back)
        e.boot_id = boot.boot_id
        boot.entry_count += 1
        boot.last_source_file, boot.last_line = e.source_file, e.line_no
        if e.tag == "init" and "sys.boot_completed=1" in e.message:
            boot.boot_completed = True
        if ts is not None:
            self._first_ts.setdefault(boot.boot_id, ts)
            if boot.start_ts_ns is None or (
                ts < boot.start_ts_ns and _starts_segment(ts, self._first_ts[boot.boot_id])
            ):
                boot.start_ts_ns = ts
            if boot.end_ts_ns is None or ts > boot.end_ts_ns or not jumped_back:
                boot.end_ts_ns = ts

        patterns = _PID_PATTERNS.get(e.tag)
        if patterns:
            for pattern, pid_group, name_group in patterns:
                m = pattern.search(e.message)
                if m:
                    self.pid_names[(boot.boot_id, int(m[pid_group]))] = m[name_group]
                    break
        if e.pid is not None:
            e.process = self.pid_names.get((boot.boot_id, e.pid))

    # -- time ----------------------------------------------------------------------------

    def _timestamp(self, ts_raw: str) -> int | None:
        cached_raw, cached = self._ts_cache
        if ts_raw == cached_raw:
            return cached
        value = self._parse_ts(ts_raw)
        self._ts_cache = (ts_raw, value)
        return value

    def _parse_ts(self, ts_raw: str) -> int | None:
        m = _WALL.fullmatch(ts_raw)
        if m:
            self.clock = self.clock or ClockKind.WALL
            year_s, mo_s, d_s, h, mi, s, frac = m.groups()
            month, day = int(mo_s), int(d_s)
            year = int(year_s) if year_s else self._infer_year(month, day)
            try:
                return wall_to_ns(year, month, day, int(h), int(mi), int(s), frac)
            except ValueError:
                return None
        m = _SECONDS.fullmatch(ts_raw)
        if m:
            secs = int(m[1])
            if self.clock is None:
                # Anything before 2000-01-01 as epoch is really "seconds since boot".
                self.clock = ClockKind.EPOCH if secs > 946_684_800 else ClockKind.MONOTONIC
            return secs * NS_PER_S + int(m[2][:9].ljust(9, "0"))
        return None

    def _infer_year(self, month: int, day: int) -> int:
        if self._year is None:
            ref_y, ref_m, ref_d = self._ref_date or (datetime.now(UTC).year, 12, 31)
            # A log dated after the file was written must be from the previous year.
            self._year = ref_y - 1 if (month, day) > (ref_m, ref_d) else ref_y
        elif self._last_md == (12, 31) and (month, day) == (1, 1):
            self._year += 1  # New Year's Eve in a continuous log
        self._last_md = (month, day)
        return self._year

    # -- boots ---------------------------------------------------------------------------

    def _boot_for(self, e: LogEntry, jumped_back: bool) -> BootSegment:
        if not self.boots:
            self.boots.append(BootSegment(0, e.source_file, e.line_no))
        current = self.boots[-1]

        stage = _boot_stage(e)
        if stage is None:
            return current

        new_boot = False
        if current.max_stage is not None:
            new_boot = stage <= current.max_stage
        elif (
            current.entry_count >= MID_RUN_ENTRIES
            or (jumped_back and current.entry_count)
            or (stage == STAGE_KERNEL and current.entry_count)  # nothing precedes this line
        ):
            new_boot = not (
                e.buffer is LogBuffer.KERNEL
                and _starts_segment(e.ts_ns, self._first_ts.get(current.boot_id))
            )

        if new_boot:
            current = BootSegment(len(self.boots), e.source_file, e.line_no, started_in_log=True)
            # boot_progress_start carries the kernel uptime in ms: long after kernel start
            # means only the Android runtime restarted.
            value = e.message.strip()
            current.soft_restart = (
                stage == STAGE_PROGRESS_START and value.isdigit() and int(value) > SOFT_RESTART_MS
            )
            self.boots.append(current)
        else:
            current.started_in_log = current.started_in_log or stage <= 2
        current.max_stage = stage if current.max_stage is None else max(current.max_stage, stage)

        if stage == STAGE_ENABLE_SCREEN:
            value = e.message.strip()
            if value.isdigit():
                current.enable_screen_ms = int(value)
        return current

    def finish(self) -> None:
        """Called once after all inputs."""


def _starts_segment(marker_ts: int | None, segment_start: int | None) -> bool:
    """A boot marker shortly before the segment's first time belongs to the same boot."""
    if marker_ts is None or segment_start is None:
        return False
    return 0 <= segment_start - marker_ts <= BOOT_PREFIX_NS


def _boot_stage(e: LogEntry) -> int | None:
    if e.buffer is LogBuffer.KERNEL and e.message.startswith("Linux version "):
        return STAGE_KERNEL  # the very first kernel line of a boot
    markers = _BOOT_MARKERS.get(e.tag)
    if not markers:
        return None
    for prefix, stage in markers:
        if e.message.startswith(prefix):
            return stage
    return None
