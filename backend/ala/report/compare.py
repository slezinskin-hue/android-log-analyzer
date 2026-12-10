"""Comparing two analyses (e.g. a good and a failing run, an old and a new build).

Findings are matched by id (rule and signature): new, gone, changed (severity or count) or
the same. Tags are compared by their share of all lines, so logs of different length can be
compared; boot KPIs and log levels are put side by side.
"""

from __future__ import annotations

import json
import statistics
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from jinja2 import Environment, PackageLoader, select_autoescape

from ala import __version__
from ala.engine import AnalysisResult
from ala.model import Level, Severity
from ala.report.data import report_data
from ala.report.health import report_health

if TYPE_CHECKING:
    from ala.anonymize import Anonymizer
    from ala.store import Store

STATUS_ORDER = {"new": 0, "changed": 1, "gone": 2, "same": 3}
TAG_FACTOR = 3.0  # share of lines must change at least this much
TAG_MIN_LINES = 20  # ... with at least this many lines on the bigger side
MAX_TAGS = 30


def _side(report: dict[str, Any], store: Store) -> dict[str, Any]:
    sess = report["session"]
    boots = report.get("boots", [])
    screen = [b["enable_screen_ms"] for b in boots if b.get("enable_screen_ms") is not None]
    levels = store.level_counts()
    errors = levels.get(Level.ERROR, 0) + levels.get(Level.FATAL, 0)
    entries = sess["entries"]
    return {
        "inputs": [i["path"] for i in report["inputs"]],
        "build": (sess.get("device") or {}).get("build_fingerprint"),
        "start_ts": sess["start_ts"],
        "end_ts": sess["end_ts"],
        "duration": sess["duration"],
        "entries": entries,
        "boots": len(boots),
        "boots_completed": sum(1 for b in boots if b.get("boot_completed")),
        "enable_screen_ms_median": int(statistics.median(screen)) if screen else None,
        "errors_per_1000": round(errors * 1000 / entries, 1) if entries else 0,
        "findings": len(report["findings"]),
        "health": report_health(report),
    }


def compare_data(base: AnalysisResult, new: AnalysisResult) -> dict[str, Any]:
    """Compare two fresh analyses (CLI)."""
    return compare_reports(
        report_data(base.session, base.store), base.store,
        report_data(new.session, new.store), new.store,
    )  # fmt: skip


def compare_reports(
    base_report: dict[str, Any], base_store: Store, new_report: dict[str, Any], new_store: Store
) -> dict[str, Any]:
    """Compare two analyses given as report data plus their stores (works for any session)."""
    b = {f["id"]: f for f in base_report["findings"]}
    n = {f["id"]: f for f in new_report["findings"]}
    rows: list[dict[str, Any]] = []
    for fid in {*b, *n}:
        fb, fn = b.get(fid), n.get(fid)
        ref = fn or fb
        assert ref is not None
        base_count = fb["count"] if fb else 0
        new_count = fn["count"] if fn else 0
        base_sev = fb["severity"] if fb else None
        new_sev = fn["severity"] if fn else None
        if fb is None:
            status = "new"
        elif fn is None:
            status = "gone"
        elif base_sev != new_sev or base_count != new_count:
            status = "changed"
        else:
            status = "same"
        rows.append(
            {
                "id": fid,
                "status": status,
                "rule_id": ref["rule_id"],
                "category": ref["category"],
                "title": ref["title"],
                "process": ref.get("process"),
                "severity": new_sev or base_sev,
                "base_severity": base_sev,
                "new_severity": new_sev,
                "base_count": base_count,
                "new_count": new_count,
            }
        )
    rows.sort(
        key=lambda r: (
            STATUS_ORDER[r["status"]],
            -Severity.parse(r["severity"]),
            -(r["new_count"] or r["base_count"]),
            r["title"],
        )
    )
    summary: dict[str, int] = {}
    for r in rows:
        summary[r["status"]] = summary.get(r["status"], 0) + 1
    levels = {}
    lb, ln = base_store.level_counts(), new_store.level_counts()
    for lvl in sorted({*lb, *ln}):
        levels[lvl.name.lower()] = (lb.get(lvl, 0), ln.get(lvl, 0))
    return {
        "tool": {"name": "android-log-analyzer", "version": __version__},
        "base": _side(base_report, base_store),
        "new": _side(new_report, new_store),
        "summary": summary,
        "findings": rows,
        "tags": _tag_changes(
            base_store,
            base_report["session"]["entries"],
            new_store,
            new_report["session"]["entries"],
        ),
        "levels": levels,
    }


def _tag_changes(
    base_store: Store, base_entries: int, new_store: Store, new_entries: int
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for errors in (True, False):
        level = Level.ERROR if errors else None
        tb = dict(base_store.top_tags(500, level))
        tn = dict(new_store.top_tags(500, level))
        total_b = max(1, base_entries)
        total_n = max(1, new_entries)
        for tag in {*tb, *tn}:
            cb, cn = tb.get(tag, 0), tn.get(tag, 0)
            if max(cb, cn) < (1 if errors else TAG_MIN_LINES):
                continue
            sb, sn = cb / total_b, cn / total_n
            if errors and cb == 0:
                change, factor = "new", None
            elif errors and cn == 0:
                change, factor = "gone", None
            elif errors:
                continue  # error tags present in both are covered by the share check below
            elif cb == 0:
                change, factor = "new", None
            elif cn == 0:
                change, factor = "gone", None
            elif sn >= sb * TAG_FACTOR:
                change, factor = "more", round(sn / sb, 1)
            elif sb >= sn * TAG_FACTOR:
                change, factor = "less", round(sb / sn, 1)
            else:
                continue
            out.append(
                {
                    "tag": tag,
                    "errors": errors,
                    "change": change,
                    "factor": factor,
                    "base_count": cb,
                    "new_count": cn,
                    "base_share": round(sb * 100, 2),
                    "new_share": round(sn * 100, 2),
                }
            )
    order = {"new": 0, "more": 1, "gone": 2, "less": 3}
    seen: set[str] = set()
    unique = []
    for t in sorted(
        out,
        key=lambda t: (order[t["change"]], not t["errors"], -max(t["base_count"], t["new_count"])),
    ):
        if t["tag"] in seen:
            continue
        seen.add(t["tag"])
        unique.append(t)
    return unique[:MAX_TAGS]


def regressions(data: dict[str, Any], threshold: Severity) -> list[dict[str, Any]]:
    """New findings at or above ``threshold``, and findings that got worse up to it.

    Findings marked ``known`` (by a baseline) are not regressions.
    """
    out = []
    for r in data["findings"]:
        sev = Severity.parse(r["severity"])
        if sev < threshold or r.get("known"):
            continue
        if r["status"] == "new" or (
            r["status"] == "changed"
            and r["base_severity"]
            and sev > Severity.parse(r["base_severity"])
        ):
            out.append(r)
    return out


def render_compare_html(data: dict[str, Any]) -> str:
    env = Environment(
        loader=PackageLoader("ala.report", "templates"),
        autoescape=select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    return env.get_template("compare.html.j2").render(
        **data, generated_at=datetime.now().strftime("%Y-%m-%d %H:%M")
    )


def render_compare_markdown(data: dict[str, Any]) -> str:
    b, n = data["base"], data["new"]
    s = data["summary"]
    lines = [
        "# Log comparison",
        "",
        "| | Base | New |",
        "|---|---|---|",
        f"| Inputs | {_md(', '.join(b['inputs']))} | {_md(', '.join(n['inputs']))} |",
        f"| Build | {_md(b['build'] or '-')} | {_md(n['build'] or '-')} |",
        f"| Log entries | {b['entries']:,} | {n['entries']:,} |",
        f"| Boots (completed) | {b['boots']} ({b['boots_completed']}) "
        f"| {n['boots']} ({n['boots_completed']}) |",
        f"| Error lines per 1000 | {b['errors_per_1000']} | {n['errors_per_1000']} |",
        f"| Findings | {b['findings']} | {n['findings']} |",
        f"| Health score | {b['health']['score']} ({b['health']['grade']}) "
        f"| {n['health']['score']} ({n['health']['grade']}) |",
        "",
        f"**New:** {s.get('new', 0)} · **changed:** {s.get('changed', 0)} · "
        f"**gone:** {s.get('gone', 0)} · **same:** {s.get('same', 0)}",
        "",
    ]
    if data["findings"]:
        lines += ["| Status | Severity | Finding | Base | New |", "|---|---|---|---:|---:|"]
        for r in data["findings"]:
            sev = r["severity"]
            if r["base_severity"] and r["new_severity"] and r["base_severity"] != r["new_severity"]:
                sev = f"{r['base_severity']} → {r['new_severity']}"
            counts = f"{r['base_count']} | {r['new_count']}"
            lines.append(f"| {r['status']} | {sev} | {_md(r['title'])} | {counts} |")
    if data["tags"]:
        lines += [
            "",
            "## Tags that changed",
            "",
            "| Tag | Change | Base | New |",
            "|---|---|---:|---:|",
        ]
        for t in data["tags"]:
            change = t["change"] + (f" ×{t['factor']}" if t["factor"] else "")
            tag = t["tag"] + (" (E/F)" if t["errors"] else "")
            lines.append(f"| {_md(tag)} | {change} | {t['base_count']} | {t['new_count']} |")
    return "\n".join(lines) + "\n"


def write_compare(
    data: dict[str, Any], path: Path, fmt: str | None = None, anonymizer: Anonymizer | None = None
) -> str:
    fmt = (fmt or path.suffix.lstrip(".") or "html").lower()
    if anonymizer is not None:
        data = anonymizer.data(data)
    if fmt in ("htm", "html"):
        content, fmt = render_compare_html(data), "html"
    elif fmt == "json":
        content = json.dumps(data, ensure_ascii=False, indent=2)
    elif fmt in ("md", "markdown"):
        content, fmt = render_compare_markdown(data), "md"
    else:
        raise ValueError(f"unknown report format: {fmt} (use html, json or md)")
    path.write_text(content, encoding="utf-8")
    return fmt


def _md(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")
