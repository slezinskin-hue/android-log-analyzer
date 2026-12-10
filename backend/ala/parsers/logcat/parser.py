"""Streaming logcat parser.

Produces one ``LogEntry`` per message line. Lines that share the exact same header (one
``Log.x()`` call printing a multi-line message, e.g. a stack trace) get the same ``group_id``.
Lines without a recognisable header are attached to the previous entry as continuations.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from ala.model import Level, LogBuffer, LogEntry
from ala.parsers.logcat.formats import LINE_FORMATS, LONG_HEADER, SEPARATOR, strip_ansi

_LEVELS: dict[str, Level] = {lvl.char: lvl for lvl in Level} | {"A": Level.FATAL}
_BUFFERS: dict[str, LogBuffer] = {b.value: b for b in LogBuffer}


@dataclass(slots=True)
class ParseStats:
    lines_total: int = 0
    parsed: int = 0
    continuation: int = 0
    skipped: int = 0
    separators: int = 0


class LogcatParser:
    """Parser state shared across files, so group ids stay unique within a session."""

    def __init__(self) -> None:
        self._next_group = 0

    def parse(
        self,
        lines: Iterable[str],
        source_file: str,
        fmt: str,
        stats: ParseStats | None = None,
    ) -> Iterator[LogEntry]:
        stats = stats if stats is not None else ParseStats()
        if fmt == "long":
            yield from self._parse_long(lines, source_file, stats)
        elif fmt in LINE_FORMATS:
            yield from self._parse_lines(lines, source_file, fmt, stats)
        else:
            raise ValueError(f"unsupported logcat format: {fmt}")

    def _new_group(self) -> int:
        self._next_group += 1
        return self._next_group

    def new_group(self) -> int:
        """A fresh group id for entries built outside the parser (e.g. from crash reports)."""
        return self._new_group()

    def feeder(self, source_file: str, fmt: str, stats: ParseStats | None = None) -> LineFeeder:
        """A one-line-at-a-time parser for live streams (line formats only)."""
        if fmt not in LINE_FORMATS:
            raise ValueError(f"live parsing needs a line format, not {fmt!r}")
        return LineFeeder(self, source_file, fmt, stats if stats is not None else ParseStats())

    def _parse_lines(
        self, lines: Iterable[str], source_file: str, fmt: str, stats: ParseStats
    ) -> Iterator[LogEntry]:
        feed = LineFeeder(self, source_file, fmt, stats).feed
        for line_no, raw in enumerate(lines, 1):
            entry = feed(raw, line_no)
            if entry is not None:
                yield entry

    def _parse_long(
        self, lines: Iterable[str], source_file: str, stats: ParseStats
    ) -> Iterator[LogEntry]:
        buffer = LogBuffer.UNKNOWN
        header: LogEntry | None = None

        for line_no, raw in enumerate(lines, 1):
            stats.lines_total += 1
            line = strip_ansi(raw.rstrip("\r\n"))
            sep = SEPARATOR.match(line) if line.startswith("--------- ") else None
            if sep:
                buffer = _BUFFERS.get(sep["buffer"], LogBuffer.UNKNOWN)
                stats.separators += 1
                continue
            m = LONG_HEADER.match(line)
            if m:
                tid_s = m["tid"]
                header = LogEntry(
                    ts_raw=m["ts"],
                    level=_LEVELS[m["level"]],
                    tag=m["tag"].strip(),
                    message="",
                    source_file=source_file,
                    line_no=line_no,
                    pid=int(m["pid"]),
                    tid=int(tid_s, 16) if tid_s.startswith("0x") else int(tid_s),
                    uid=m["uid"],
                    buffer=buffer,
                    group_id=self._new_group(),
                )
                stats.skipped += 1  # the header line itself carries no message
                continue
            if header is None or not line:
                stats.skipped += 1  # blank lines separate records
                continue
            stats.parsed += 1
            yield _continuation(header, line, line_no)


class LineFeeder:
    """Parses lines of one source one at a time, keeping buffer and grouping state."""

    def __init__(self, parser: LogcatParser, source_file: str, fmt: str, stats: ParseStats):
        pattern = LINE_FORMATS[fmt]
        self._parser = parser
        self._match = pattern.match
        self._has_ts = "ts" in pattern.groupindex
        self._has_pid = "pid" in pattern.groupindex
        self._has_tid = "tid" in pattern.groupindex
        self._has_uid = "uid" in pattern.groupindex
        self.source_file = source_file
        self.stats = stats
        self._buffer = LogBuffer.UNKNOWN
        self._prev: LogEntry | None = None
        self._prev_key: tuple[object, ...] | None = None

    def feed(self, raw: str, line_no: int) -> LogEntry | None:
        stats = self.stats
        stats.lines_total += 1
        line = strip_ansi(raw.rstrip("\r\n"))
        if line.startswith("--------- "):
            sep = SEPARATOR.match(line)
            if sep:
                self._buffer = _BUFFERS.get(sep["buffer"], LogBuffer.UNKNOWN)
                stats.separators += 1
                return None

        m = self._match(line)
        prev = self._prev
        if m is None:
            if prev is None or not line.strip():
                stats.skipped += 1
                return None
            stats.continuation += 1
            return _continuation(prev, line, line_no)

        ts = m["ts"] if self._has_ts else ""
        pid = int(m["pid"]) if self._has_pid else None
        tid = int(m["tid"]) if self._has_tid else None
        level = _LEVELS[m["level"]]
        tag = m["tag"].strip()
        key = (ts, pid, tid, level, tag, self._buffer)
        same = key == self._prev_key and prev is not None
        group = prev.group_id if same and prev is not None else self._parser._new_group()
        self._prev_key = key
        self._prev = LogEntry(
            ts_raw=ts,
            level=level,
            tag=tag,
            message=m["msg"] or "",
            source_file=self.source_file,
            line_no=line_no,
            pid=pid,
            tid=tid,
            uid=m["uid"] if self._has_uid else None,
            buffer=self._buffer,
            group_id=group,
        )
        stats.parsed += 1
        return self._prev


def _continuation(prev: LogEntry, message: str, line_no: int) -> LogEntry:
    return LogEntry(
        ts_raw=prev.ts_raw,
        level=prev.level,
        tag=prev.tag,
        message=message,
        source_file=prev.source_file,
        line_no=line_no,
        pid=prev.pid,
        tid=prev.tid,
        uid=prev.uid,
        buffer=prev.buffer,
        group_id=prev.group_id,
    )
