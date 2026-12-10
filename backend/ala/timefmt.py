"""Converting between log timestamps and nanoseconds, and formatting them for people."""

from __future__ import annotations

from functools import lru_cache

from ala.model.session import ClockKind

NS_PER_S = 1_000_000_000


@lru_cache(maxsize=4096)
def days_from_civil(year: int, month: int, day: int) -> int:
    """Days since 1970-01-01 for a proleptic Gregorian date (Howard Hinnant's algorithm)."""
    if not (1 <= month <= 12 and 1 <= day <= _days_in_month(year, month)):
        raise ValueError(f"invalid date {year:04d}-{month:02d}-{day:02d}")
    y = year - (month <= 2)
    era = (y if y >= 0 else y - 399) // 400
    yoe = y - era * 400
    mp = (month + 9) % 12
    doy = (153 * mp + 2) // 5 + day - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def civil_from_days(z: int) -> tuple[int, int, int]:
    z += 719468
    era = (z if z >= 0 else z - 146096) // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    y = yoe + era * 400
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    d = doy - (153 * mp + 2) // 5 + 1
    m = mp + 3 if mp < 10 else mp - 9
    return y + (m <= 2), m, d


def _days_in_month(year: int, month: int) -> int:
    if month == 2:
        leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
        return 29 if leap else 28
    return 30 if month in (4, 6, 9, 11) else 31


def wall_to_ns(year: int, month: int, day: int, h: int, mi: int, s: int, frac: str) -> int:
    """Wall-clock components to ns since the epoch, treating the wall clock as UTC."""
    secs = days_from_civil(year, month, day) * 86400 + h * 3600 + mi * 60 + s
    return secs * NS_PER_S + int(frac[:9].ljust(9, "0"))


def format_ts(ts_ns: int | None, clock: ClockKind | None = ClockKind.WALL) -> str:
    """Human-readable timestamp: ``2026-12-10 08:00:21.731`` or ``+5.120 s`` (monotonic)."""
    if ts_ns is None:
        return "-"
    if clock is ClockKind.MONOTONIC:
        return f"+{ts_ns / NS_PER_S:.3f} s"
    secs, ns = divmod(ts_ns, NS_PER_S)
    days, rem = divmod(secs, 86400)
    y, m, d = civil_from_days(days)
    h, rem = divmod(rem, 3600)
    mi, s = divmod(rem, 60)
    return f"{y:04d}-{m:02d}-{d:02d} {h:02d}:{mi:02d}:{s:02d}.{ns // 1_000_000:03d}"


def format_duration(ns: int) -> str:
    """``1 h 02 min``, ``3 min 05 s``, ``12.3 s``, ``250 ms``."""
    sign = "-" if ns < 0 else ""
    ns = abs(ns)
    if ns < NS_PER_S:
        return f"{sign}{ns // 1_000_000} ms"
    secs = ns / NS_PER_S
    if secs < 60:
        return f"{sign}{secs:.1f} s"
    total = int(secs)
    days, rem = divmod(total, 86400)
    h, rem = divmod(rem, 3600)
    mi, s = divmod(rem, 60)
    if days:
        return f"{sign}{days} d {h} h"
    if h:
        return f"{sign}{h} h {mi:02d} min"
    return f"{sign}{mi} min {s:02d} s"
