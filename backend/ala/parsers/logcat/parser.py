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

    def _parse_lines(
        self, lines: Iterable[str], source_file: str, fmt: str, stats: ParseStats
    ) -> Iterator[LogEntry]:
        pattern = LINE_FORMATS[fmt]
        match = pattern.match
        has_ts = "ts" in pattern.groupindex
        has_pid = "pid" in pattern.groupindex
        has_tid = "tid" in pattern.groupindex
        has_uid = "uid" in pattern.groupindex
        buffer = LogBuffer.UNKNOWN
        prev: LogEntry | None = None
        prev_key: tuple[object, ...] | None = None

        for line_no, raw in enumerate(lines, 1):
            stats.lines_total += 1
            line = strip_ansi(raw.rstrip("\r\n"))
            if line.startswith("--------- "):
                sep = SEPARATOR.match(line)
                if sep:
                    buffer = _BUFFERS.get(sep["buffer"], LogBuffer.UNKNOWN)
                    stats.separators += 1
                    continue

            m = match(line)
            if m is None:
                if prev is None or not line.strip():
                    stats.skipped += 1
                    continue
                stats.continuation += 1
                yield _continuation(prev, line, line_no)
                continue

            ts = m["ts"] if has_ts else ""
            pid = int(m["pid"]) if has_pid else None
            tid = int(m["tid"]) if has_tid else None
            level = _LEVELS[m["level"]]
            tag = m["tag"].strip()
            key = (ts, pid, tid, level, tag, buffer)
            group = prev.group_id if key == prev_key and prev is not None else self._new_group()
            prev_key = key
            prev = LogEntry(
                ts_raw=ts,
                level=level,
                tag=tag,
                message=m["msg"] or "",
                source_file=source_file,
                line_no=line_no,
                pid=pid,
                tid=tid,
                uid=m["uid"] if has_uid else None,
                buffer=buffer,
                group_id=group,
            )
            stats.parsed += 1
            yield prev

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
