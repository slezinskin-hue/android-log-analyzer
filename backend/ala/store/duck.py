"""DuckDB-backed storage of parsed log entries for one session."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any

import duckdb
import pyarrow as pa

from ala.model import Level, LogEntry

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

    def count(self) -> int:
        return self._scalar("SELECT count(*) FROM log")

    def level_counts(self) -> dict[Level, int]:
        rows = self.con.execute("SELECT level, count(*) FROM log GROUP BY level").fetchall()
        return {Level(lvl): n for lvl, n in sorted(rows)}

    def top_tags(self, limit: int = 15, min_level: Level | None = None) -> list[tuple[str, int]]:
        where = "WHERE level >= ?" if min_level is not None else ""
        params: list[Any] = [int(min_level)] if min_level is not None else []
        rows = self.con.execute(
            f"SELECT tag, count(*) AS n FROM log {where} GROUP BY tag ORDER BY n DESC, tag LIMIT ?",
            [*params, limit],
        ).fetchall()
        return [(tag, n) for tag, n in rows]

    def top_processes(self, limit: int = 15) -> list[tuple[str, int]]:
        rows = self.con.execute(
            """
            SELECT coalesce(process, 'pid ' || pid::VARCHAR, '?') AS p, count(*) AS n
            FROM log GROUP BY p ORDER BY n DESC, p LIMIT ?
            """,
            [limit],
        ).fetchall()
        return [(p, n) for p, n in rows]

    def per_minute(self) -> list[MinuteBucket]:
        rows = self.con.execute(
            """
            SELECT ts_ns // 60000000000 AS minute, count(*),
                   count(*) FILTER (WHERE level >= ?)
            FROM log WHERE ts_ns IS NOT NULL GROUP BY minute ORDER BY minute
            """,
            [int(Level.ERROR)],
        ).fetchall()
        return [MinuteBucket(m, t, e) for m, t, e in rows]

    def top_tags_between(self, start_ns: int, end_ns: int, limit: int = 3) -> list[tuple[str, int]]:
        rows = self.con.execute(
            """
            SELECT tag, count(*) AS n FROM log WHERE ts_ns >= ? AND ts_ns < ?
            GROUP BY tag ORDER BY n DESC, tag LIMIT ?
            """,
            [start_ns, end_ns, limit],
        ).fetchall()
        return [(tag, n) for tag, n in rows]

    def lines(self, source_file: str, start: int, end: int, limit: int = 200) -> list[StoredLine]:
        rows = self.con.execute(
            """
            SELECT line_no, ts_raw, pid, tid, level, tag, message FROM log
            WHERE source_file = ? AND line_no BETWEEN ? AND ?
            ORDER BY line_no LIMIT ?
            """,
            [source_file, start, end, limit],
        ).fetchall()
        return [StoredLine(r[0], r[1], r[2], r[3], Level(r[4]), r[5], r[6]) for r in rows]

    def _scalar(self, sql: str) -> int:
        rows = self.con.execute(sql).fetchall()  # fetchall: leaves no pending result behind
        return int(rows[0][0]) if rows else 0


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
