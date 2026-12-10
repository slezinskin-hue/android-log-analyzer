"""DuckDB-backed storage of parsed log entries for one session."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any

import duckdb
import pyarrow as pa

from ala.model import DumpsysSection, Level, LogEntry

_SCHEMA = pa.schema(
    [
        ("id", pa.int64()),
        ("ts_ns", pa.int64()),
        ("ts_raw", pa.string()),
        ("boot_id", pa.int32()),
        ("buffer", pa.string()),
        ("level", pa.int8()),
        ("pid", pa.int32()),
        ("tid", pa.int32()),
        ("uid", pa.string()),
        ("process", pa.string()),
        ("tag", pa.string()),
        ("message", pa.string()),
        ("source_file", pa.string()),
        ("line_no", pa.int32()),
        ("group_id", pa.int64()),
    ]
)

_DDL = """
CREATE TABLE IF NOT EXISTS log (
    id BIGINT, ts_ns BIGINT, ts_raw VARCHAR, boot_id INTEGER, buffer VARCHAR,
    level TINYINT, pid INTEGER, tid INTEGER, uid VARCHAR, process VARCHAR,
    tag VARCHAR, message VARCHAR, source_file VARCHAR, line_no INTEGER, group_id BIGINT
);
CREATE TABLE IF NOT EXISTS procs (boot_id INTEGER, pid INTEGER, process VARCHAR);
CREATE TABLE IF NOT EXISTS dumpsys (
    idx INTEGER, source_file VARCHAR, service VARCHAR, start_line INTEGER, end_line INTEGER,
    time VARCHAR, raw_text VARCHAR, parsed VARCHAR
);
"""


@dataclass(frozen=True, slots=True)
class StoredLine:
    line_no: int
    ts_raw: str
    pid: int | None
    tid: int | None
    level: Level
    tag: str
    message: str

    def render(self) -> str:
        pid = "" if self.pid is None else f"{self.pid:>5}"
        tid = "" if self.tid is None else f"{self.tid:>5}"
        return f"{self.ts_raw} {pid} {tid} {self.level.char} {self.tag}: {self.message}".strip()


@dataclass(frozen=True, slots=True)
class MinuteBucket:
    minute: int  # ts_ns // 60e9
    total: int
    errors: int  # level >= ERROR


class Store:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.con = duckdb.connect(str(path) if path else ":memory:")
        self.con.execute(_DDL)

    def __enter__(self) -> Store:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self.con.close()

    def writer(self, batch_size: int = 100_000) -> LogWriter:
        return LogWriter(self, batch_size)

    # -- post-processing ---------------------------------------------------------------

    def apply_process_names(self, names: dict[tuple[int, int], str]) -> None:
        """Fill ``process`` for lines logged before the PID's name became known."""
        if not names:
            return
        rows = [(boot, pid, name) for (boot, pid), name in names.items()]
        table = pa.table(
            {
                "boot_id": pa.array([r[0] for r in rows], pa.int32()),
                "pid": pa.array([r[1] for r in rows], pa.int32()),
                "process": pa.array([r[2] for r in rows], pa.string()),
            }
        )
        self.con.register("_procs", table)
        self.con.execute("INSERT INTO procs SELECT * FROM _procs")
        self.con.unregister("_procs")
        self.con.execute(
            """
            UPDATE log SET process = p.process FROM procs p
            WHERE log.process IS NULL AND log.boot_id = p.boot_id AND log.pid = p.pid
            """
        )

    # -- queries -----------------------------------------------------------------------
    # Reads go through a fresh cursor so they can run on API threads while a live session
    # keeps writing through ``self.con``.

    def _rows(self, sql: str, params: list[Any] | None = None) -> list[tuple[Any, ...]]:
        cur = self.con.cursor()
        try:
            return cur.execute(sql, params or []).fetchall()
        finally:
            cur.close()

    def count(self) -> int:
        return int(self._rows("SELECT count(*) FROM log")[0][0])

    def level_counts(self) -> dict[Level, int]:
        rows = self._rows("SELECT level, count(*) FROM log GROUP BY level")
        return {Level(lvl): n for lvl, n in sorted(rows)}

    def top_tags(self, limit: int = 15, min_level: Level | None = None) -> list[tuple[str, int]]:
        where = "WHERE level >= ?" if min_level is not None else ""
        params: list[Any] = [int(min_level)] if min_level is not None else []
        rows = self._rows(
            f"SELECT tag, count(*) AS n FROM log {where} GROUP BY tag ORDER BY n DESC, tag LIMIT ?",
            [*params, limit],
        )
        return [(tag, n) for tag, n in rows]

    def top_processes(self, limit: int = 15) -> list[tuple[str, int]]:
        rows = self._rows(
            """
            SELECT coalesce(process, 'pid ' || pid::VARCHAR, '?') AS p, count(*) AS n
            FROM log GROUP BY p ORDER BY n DESC, p LIMIT ?
            """,
            [limit],
        )
        return [(p, n) for p, n in rows]

    def per_minute(self) -> list[MinuteBucket]:
        rows = self._rows(
            """
            SELECT ts_ns // 60000000000 AS minute, count(*),
                   count(*) FILTER (WHERE level >= ?)
            FROM log WHERE ts_ns IS NOT NULL GROUP BY minute ORDER BY minute
            """,
            [int(Level.ERROR)],
        )
        return [MinuteBucket(m, t, e) for m, t, e in rows]

    def top_tags_between(self, start_ns: int, end_ns: int, limit: int = 3) -> list[tuple[str, int]]:
        rows = self._rows(
            """
            SELECT tag, count(*) AS n FROM log WHERE ts_ns >= ? AND ts_ns < ?
            GROUP BY tag ORDER BY n DESC, tag LIMIT ?
            """,
            [start_ns, end_ns, limit],
        )
        return [(tag, n) for tag, n in rows]

    def lines(self, source_file: str, start: int, end: int, limit: int = 200) -> list[StoredLine]:
        rows = self._rows(
            """
            SELECT line_no, ts_raw, pid, tid, level, tag, message FROM log
            WHERE source_file = ? AND line_no BETWEEN ? AND ?
            ORDER BY line_no LIMIT ?
            """,
            [source_file, start, end, limit],
        )
        if rows:
            return [StoredLine(r[0], r[1], r[2], r[3], Level(r[4]), r[5], r[6]) for r in rows]
        return [
            StoredLine(r["line_no"], "", None, None, Level.INFO, r["tag"], r["message"])
            for r in self.dumpsys_rows(source_file, start, end, limit)
        ]

    # -- dumpsys snapshots ---------------------------------------------------------------

    def add_dumpsys(self, section: DumpsysSection) -> int:
        """Store a parsed section; returns its index. Call from the writing thread."""
        idx = int(self.con.execute("SELECT count(*) FROM dumpsys").fetchall()[0][0])
        self.con.execute(
            "INSERT INTO dumpsys VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                idx,
                section.source_file,
                section.service,
                section.start_line,
                section.end_line,
                section.time,
                section.raw_text,
                json.dumps(section.parsed) if section.parsed is not None else None,
            ],
        )
        return idx

    def dumpsys_list(self) -> list[dict[str, Any]]:
        rows = self._rows(
            """
            SELECT idx, service, source_file, start_line, end_line, time, length(raw_text),
                   json_extract_string(parsed, '$.kind')
            FROM dumpsys ORDER BY idx
            """
        )
        keys = ("index", "service", "source_file", "start_line", "end_line", "time", "size", "kind")
        return [dict(zip(keys, r, strict=True)) for r in rows]

    def dumpsys_text(self, idx: int) -> str | None:
        rows = self._rows("SELECT raw_text FROM dumpsys WHERE idx = ?", [idx])
        return str(rows[0][0]) if rows else None

    def dumpsys_parsed(self, idx: int) -> dict[str, Any] | None:
        rows = self._rows("SELECT parsed FROM dumpsys WHERE idx = ?", [idx])
        return json.loads(rows[0][0]) if rows and rows[0][0] else None

    def dumpsys_by_kind(self, kind: str) -> list[tuple[int, str | None, dict[str, Any]]]:
        rows = self._rows(
            """
            SELECT idx, time, parsed FROM dumpsys
            WHERE json_extract_string(parsed, '$.kind') = ? ORDER BY idx
            """,
            [kind],
        )
        return [(r[0], r[1], json.loads(r[2])) for r in rows]

    def dumpsys_rows(
        self, source_file: str, start: int, end: int, limit: int = 200
    ) -> list[dict[str, Any]]:
        """Lines of a stored dumpsys section, shaped like log rows (for evidence)."""
        found = self._rows(
            """
            SELECT service, start_line, raw_text FROM dumpsys
            WHERE source_file = ? AND start_line <= ? AND end_line >= ? ORDER BY idx LIMIT 1
            """,
            [source_file, end, start],
        )
        if not found:
            return []
        service, first, text = found[0]
        lines = text.split("\n")
        out: list[dict[str, Any]] = []
        for n in range(max(start, first), end + 1):
            i = n - first
            if i >= len(lines) or len(out) >= limit:
                break
            out.append(
                {
                    "id": -n,
                    "line_no": n,
                    "ts_raw": "",
                    "ts_ns": None,
                    "boot_id": None,
                    "buffer": "dumpsys",
                    "level": int(Level.INFO),
                    "pid": None,
                    "tid": None,
                    "uid": None,
                    "process": None,
                    "tag": service,
                    "message": lines[i],
                    "source_file": source_file,
                }
            )
        return out

    # -- filtered log access (``where`` comes from ``ala.query.compile_query``) -----------

    def query_logs(
        self, where: str, params: list[Any], offset: int, limit: int
    ) -> list[dict[str, Any]]:
        rows = self._rows(
            f"SELECT {', '.join(LOG_COLUMNS)} FROM log WHERE {where} ORDER BY id LIMIT ? OFFSET ?",
            [*params, limit, offset],
        )
        return [dict(zip(LOG_COLUMNS, r, strict=True)) for r in rows]

    def count_logs(self, where: str, params: list[Any]) -> int:
        return int(self._rows(f"SELECT count(*) FROM log WHERE {where}", params)[0][0])

    def locate(self, where: str, params: list[Any], source_file: str, line_no: int) -> int | None:
        """Position (in the filtered, id-ordered list) of the first row at or after a line."""
        found = self._rows(
            "SELECT min(id) FROM log WHERE source_file = ? AND line_no >= ?",
            [source_file, line_no],
        )
        target = found[0][0] if found else None
        if target is None:
            return None
        return self.count_logs(f"({where}) AND id < ?", [*params, target])


LOG_COLUMNS = (
    "id",
    "line_no",
    "ts_raw",
    "ts_ns",
    "boot_id",
    "buffer",
    "level",
    "pid",
    "tid",
    "uid",
    "process",
    "tag",
    "message",
    "source_file",
)


class LogWriter:
    """Buffers entries in columns and inserts them into DuckDB in Arrow batches."""

    def __init__(self, store: Store, batch_size: int) -> None:
        self._store = store
        self._batch_size = batch_size
        self._next_id = store.count()
        self._reset()

    def _reset(self) -> None:
        self._cols: dict[str, list[Any]] = {name: [] for name in _SCHEMA.names}
        self._n = 0

    def add(self, e: LogEntry) -> None:
        c = self._cols
        c["id"].append(self._next_id)
        c["ts_ns"].append(e.ts_ns)
        c["ts_raw"].append(e.ts_raw)
        c["boot_id"].append(e.boot_id)
        c["buffer"].append(e.buffer.value)
        c["level"].append(e.level.value)
        c["pid"].append(e.pid)
        c["tid"].append(e.tid)
        c["uid"].append(e.uid)
        c["process"].append(e.process)
        c["tag"].append(e.tag)
        c["message"].append(e.message)
        c["source_file"].append(e.source_file)
        c["line_no"].append(e.line_no)
        c["group_id"].append(e.group_id)
        self._next_id += 1
        self._n += 1
        if self._n >= self._batch_size:
            self.flush()

    def flush(self) -> None:
        if not self._n:
            return
        table = pa.table(self._cols, schema=_SCHEMA)
        con = self._store.con
        con.register("_batch", table)
        con.execute("INSERT INTO log SELECT * FROM _batch")
        con.unregister("_batch")
        self._reset()

    def close(self) -> None:
        self.flush()
