from datetime import UTC, datetime

from ala.model import ClockKind, Level, LogEntry
from ala.normalize import Normalizer
from ala.timefmt import NS_PER_S, format_duration, format_ts, wall_to_ns


def entry(ts: str, tag: str = "T", msg: str = "", pid: int = 1, line: int = 1) -> LogEntry:
    return LogEntry(ts, Level.INFO, tag, msg, "f", line, pid=pid, tid=pid)


def mtime(y: int, m: int, d: int) -> float:
    return datetime(y, m, d, 12, tzinfo=UTC).timestamp()


def feed(n: Normalizer, *entries: LogEntry) -> list[LogEntry]:
    for e in entries:
        n.process(e)
    return list(entries)


def test_wall_time_with_forced_year() -> None:
    n = Normalizer(year=2026)
    [e] = feed(n, entry("12-10 08:00:21.731"))
    assert e.ts_ns == wall_to_ns(2026, 12, 10, 8, 0, 21, "731")
    assert format_ts(e.ts_ns) == "2026-12-10 08:00:21.731"
    assert n.clock is ClockKind.WALL


def test_year_inferred_from_file_mtime() -> None:
    n = Normalizer()
    n.start_file(mtime(2027, 1, 5))
    [e] = feed(n, entry("12-30 23:00:00.000"))  # written in January -> log is from last year
    assert format_ts(e.ts_ns).startswith("2026-12-30")


def test_new_year_rollover() -> None:
    n = Normalizer(year=2026)
    a, b = feed(n, entry("12-31 23:59:59.900"), entry("01-01 00:00:00.100"))
    assert format_ts(b.ts_ns).startswith("2027-01-01")
    assert b.ts_ns is not None and a.ts_ns is not None and b.ts_ns > a.ts_ns
    assert not n.clock_jumps


def test_explicit_year_epoch_and_monotonic() -> None:
    n = Normalizer()
    [e] = feed(n, entry("2025-06-01 10:00:00.000"))
    assert format_ts(e.ts_ns).startswith("2025-06-01")
    epoch = Normalizer()
    [e] = feed(epoch, entry("1765353601.123456"))
    assert e.ts_ns == 1765353601_123456000 and epoch.clock is ClockKind.EPOCH
    mono = Normalizer()
    [e] = feed(mono, entry("5.120"))
    assert e.ts_ns == 5_120_000_000 and mono.clock is ClockKind.MONOTONIC
    assert format_ts(e.ts_ns, ClockKind.MONOTONIC) == "+5.120 s"


def test_invalid_date_gives_no_timestamp() -> None:
    [e] = feed(Normalizer(year=2026), entry("02-30 10:00:00.000"))
    assert e.ts_ns is None


def test_clock_jumps() -> None:
    n = Normalizer(year=2026)
    feed(
        n,
        entry("01-01 00:00:05.000", line=1),
        entry("12-10 10:00:00.000", line=2),  # RTC set: forward jump
        entry("12-10 09:59:58.000", line=3),  # small step back: tolerated
        entry("12-10 09:00:00.000", line=4),  # real backward jump
    )
    assert [(j.line_no, j.delta_ns > 0) for j in n.clock_jumps] == [(2, True), (4, False)]


def test_unset_rtc_stamps_do_not_stretch_the_session() -> None:
    n = Normalizer()
    a, b = feed(n, entry("1971-07-20 15:02:10.831"), entry("2026-12-10 18:48:05.019"))
    assert a.ts_ns is not None  # kept on the entry
    assert format_ts(n.start_ts_ns) == "2026-12-10 18:48:05.019"
    assert n.start_ts_ns == n.end_ts_ns == b.ts_ns


def test_boot_segmentation_from_start_and_reboot() -> None:
    n = Normalizer(year=2026)
    feed(
        n,
        entry("12-10 10:00:00.000", "init", "init first stage started!", line=1),
        entry("12-10 10:00:04.000", "boot_progress_start", "4000", line=2),
        entry("12-10 10:00:20.000", "boot_progress_enable_screen", "20000", line=3),
        entry("12-10 10:05:00.000", "X", "work", line=4),
        entry("12-10 10:06:00.000", "init", "init first stage started!", line=5),
        entry("12-10 10:06:05.000", "init", "init second stage started!", line=6),
    )
    assert len(n.boots) == 2
    first, second = n.boots
    assert first.started_in_log and first.enable_screen_ms == 20000
    assert (first.first_line, first.last_line, first.entry_count) == (1, 4, 4)
    assert second.first_line == 5 and second.entry_count == 2


def test_log_starting_mid_run_then_reboot() -> None:
    n = Normalizer(year=2026)
    work = [entry(f"12-10 10:00:{i:02d}.000", line=i + 1) for i in range(50)]
    feed(n, *work, entry("12-10 10:01:00.000", "boot_progress_start", "5000", line=99))
    assert len(n.boots) == 2
    assert not n.boots[0].started_in_log and n.boots[1].started_in_log


def test_few_lines_before_first_marker_belong_to_same_boot() -> None:
    n = Normalizer(year=2026)
    feed(
        n,
        entry("12-10 10:00:00.000", "kernel", "early", line=1),
        entry("12-10 10:00:01.000", "init", "init first stage started!", line=2),
    )
    assert len(n.boots) == 1 and n.boots[0].started_in_log


def test_boot_completed_flag() -> None:
    n = Normalizer(year=2026)
    feed(n, entry("12-10 10:00:00.000", "init", "processing action (sys.boot_completed=1)"))
    assert n.boots[0].boot_completed


def test_pid_names_learnt_and_applied() -> None:
    n = Normalizer(year=2026)
    am, crash = feed(
        n,
        entry("12-10 10:00:00.000", "ActivityManager", "Start proc 1420:com.x/u0a1 for", pid=800),
        entry("12-10 10:00:01.000", "AndroidRuntime", "boom", pid=1420),
    )
    assert crash.process == "com.x"
    assert n.pid_names[(0, 1420)] == "com.x"
    assert am.process is None  # pid 800 unknown


def test_format_duration() -> None:
    assert format_duration(250_000_000) == "250 ms"
    assert format_duration(12 * NS_PER_S + 300_000_000) == "12.3 s"
    assert format_duration(185 * NS_PER_S) == "3 min 05 s"
    assert format_duration(-3725 * NS_PER_S) == "-1 h 02 min"
    assert format_duration(90000 * NS_PER_S) == "1 d 1 h"
