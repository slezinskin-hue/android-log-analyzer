"""Turning an analysis result into plain data, shared by the JSON and HTML reports."""

from __future__ import annotations

from typing import Any

from ala import __version__
from ala.model import Finding, Level, Session
from ala.report.health import health
from ala.store import Store
from ala.timefmt import format_duration, format_ts

EVIDENCE_LINES = 40


def finding_data(f: Finding, session: Session) -> dict[str, Any]:
    clock = session.clock
    return {
        "id": f.id,
        "rule_id": f.rule_id,
        "category": f.category.value,
        "severity": f.severity.name.lower(),
        "title": f.title,
        "description": f.description,
        "hint": f.hint,
        "signature": f.signature,
        "count": f.count,
        "process": f.process,
        "first_ts_ns": f.first_ts_ns,
        "last_ts_ns": f.last_ts_ns,
        "first_ts": format_ts(f.first_ts_ns, clock) if f.first_ts_ns is not None else None,
        "last_ts": format_ts(f.last_ts_ns, clock) if f.last_ts_ns is not None else None,
        "evidence": [
            {"source_file": e.source_file, "start_line": e.start_line, "end_line": e.end_line}
            for e in f.evidence
        ],
        "related": list(f.related),
    }


def evidence_lines(
    evidence: list[dict[str, Any]], store: Store, limit: int = EVIDENCE_LINES
) -> list[str]:
    """The log lines behind a finding, with ``…`` between non-adjacent ranges."""
    out: list[str] = []
    for ev in evidence:
        if len(out) >= limit:
            break
        if out:
            out.append("…")
        rows = store.lines(ev["source_file"], ev["start_line"], ev["end_line"], limit - len(out))
        out.extend(f"{r.line_no:>7}  {r.render()}" for r in rows)
    return out


def add_lines(data: dict[str, Any], store: Store) -> dict[str, Any]:
    """Attach evidence lines to every finding of a report (in place, returns ``data``)."""
    for item in data["findings"]:
        item["lines"] = evidence_lines(item["evidence"], store)
    return data


def report_data(session: Session, store: Store, *, with_lines: bool = False) -> dict[str, Any]:
    clock = session.clock
    severities: dict[str, int] = {}
    for f in session.findings:
        key = f.severity.name.lower()
        severities[key] = severities.get(key, 0) + 1

    findings = [finding_data(f, session) for f in session.findings]

    duration = (
        session.end_ts_ns - session.start_ts_ns
        if session.start_ts_ns is not None and session.end_ts_ns is not None
        else None
    )
    data: dict[str, Any] = {
        "tool": {"name": "android-log-analyzer", "version": __version__},
        "session": {
            "id": session.id,
            "clock": session.clock.value if session.clock else None,
            "start_ts": format_ts(session.start_ts_ns, clock),
            "end_ts": format_ts(session.end_ts_ns, clock),
            "duration": format_duration(duration) if duration is not None else None,
            "entries": session.entry_count,
            "boots": session.boot_count,
            "device": {
                "build_fingerprint": session.device.build_fingerprint,
                "manufacturer": session.device.manufacturer,
                "model": session.device.model,
                "android_version": session.device.android_version,
                "sdk_int": session.device.sdk_int,
                "timezone": session.device.timezone,
                "kernel_version": session.device.kernel_version,
            },
        },
        "inputs": [
            {
                "path": i.path,
                "kind": i.kind.value if i.kind else None,
                "format": i.format,
                "encoding": i.encoding,
                "size_bytes": i.size_bytes,
                "lines_total": i.lines_total,
                "lines_parsed": i.lines_parsed,
                "lines_continuation": i.lines_continuation,
                "lines_skipped": i.lines_skipped,
                "note": i.note,
            }
            for i in session.inputs
        ],
        "boots": [
            {
                "boot_id": b.boot_id,
                "started_in_log": b.started_in_log,
                "start_ts": format_ts(b.start_ts_ns, clock),
                "end_ts": format_ts(b.end_ts_ns, clock),
                "entries": b.entry_count,
                "enable_screen_ms": b.enable_screen_ms,
                "boot_completed": b.boot_completed,
                "source_file": b.source_file,
                "first_line": b.first_line,
            }
            for b in session.boots
        ],
        "summary": {"findings": len(session.findings), "by_severity": severities},
        "health": health(session.findings),
        "findings": findings,
        "stats": {
            "levels": {lvl.name.lower(): n for lvl, n in store.level_counts().items()},
            "top_tags": store.top_tags(15),
            "top_error_tags": store.top_tags(15, Level.ERROR),
            "top_processes": store.top_processes(15),
        },
        "timeline": [
            {
                "ts": format_ts(ev.ts_ns, clock),
                "ts_ns": ev.ts_ns,
                "lane": ev.lane,
                "kind": ev.kind,
                "label": ev.label,
                "finding_id": ev.finding_id,
            }
            for ev in session.timeline
        ],
    }
    return add_lines(data, store) if with_lines else data
