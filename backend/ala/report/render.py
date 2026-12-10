"""Report writers: JSON and a single self-contained HTML file."""

from __future__ import annotations

import copy
import json
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from jinja2 import Environment, PackageLoader, select_autoescape

from ala.engine import AnalysisResult
from ala.model import Severity
from ala.report.data import add_lines, report_data
from ala.report.text import junit_xml, markdown_report
from ala.store import MinuteBucket, Store

if TYPE_CHECKING:
    from ala.anonymize import Anonymizer
    from ala.baseline import Baseline

CHART_W, CHART_H = 900, 160


def to_json(
    result: AnalysisResult,
    anonymizer: Anonymizer | None = None,
    baseline: Baseline | None = None,
) -> str:
    data = text_data(result, anonymizer, baseline)
    return json.dumps(data, ensure_ascii=False, indent=2)


def to_html(
    result: AnalysisResult,
    anonymizer: Anonymizer | None = None,
    baseline: Baseline | None = None,
) -> str:
    return render_html(
        report_data(result.session, result.store), result.store, anonymizer, baseline
    )


def render_html(
    data: dict[str, Any],
    store: Store,
    anonymizer: Anonymizer | None = None,
    baseline: Baseline | None = None,
) -> str:
    """Render report data (as from ``report_data``) to HTML, adding evidence lines and chart."""
    env = Environment(
        loader=PackageLoader("ala.report", "templates"),
        autoescape=select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    data = add_lines(copy.deepcopy(data), store)
    if baseline is not None:
        baseline.mark(data["findings"])
    if anonymizer is not None:
        data = anonymizer.data(data)
    data["generated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    data["chart"] = rate_chart(store.per_minute())
    data["titles"] = {f["id"]: f["title"] for f in data["findings"]}
    return env.get_template("report.html.j2").render(**data)


REPORT_FORMATS = {
    "html": "html",
    "htm": "html",
    "json": "json",
    "md": "md",
    "markdown": "md",
    "xml": "junit",
    "junit": "junit",
}


def text_data(
    result: AnalysisResult,
    anonymizer: Anonymizer | None = None,
    baseline: Baseline | None = None,
) -> dict[str, Any]:
    """Report data with evidence lines, known problems marked, anonymized if asked."""
    data = report_data(result.session, result.store, with_lines=True)
    if baseline is not None:
        baseline.mark(data["findings"])
    return anonymizer.data(data) if anonymizer is not None else data


def write_report(
    result: AnalysisResult,
    path: Path,
    fmt: str | None = None,
    anonymizer: Anonymizer | None = None,
    fail_at: Severity = Severity.HIGH,
    baseline: Baseline | None = None,
) -> str:
    """Write a report; the format comes from ``fmt`` or the file extension.

    Formats: html, json, md (Markdown) and junit (``.xml``; findings at or above ``fail_at``
    are failed test cases, known problems from ``baseline`` are skipped ones).
    """
    key = (fmt or path.suffix.lstrip(".") or "html").lower()
    fmt = REPORT_FORMATS.get(key)
    if fmt == "html":
        content = to_html(result, anonymizer, baseline)
    elif fmt == "json":
        content = to_json(result, anonymizer, baseline)
    elif fmt == "md":
        content = markdown_report(text_data(result, anonymizer, baseline))
    elif fmt == "junit":
        content = junit_xml(text_data(result, anonymizer, baseline), fail_at)
    else:
        raise ValueError(f"unknown report format: {key} (use html, json, md or xml)")
    path.write_text(content, encoding="utf-8")
    return fmt


def rate_chart(buckets: list[MinuteBucket]) -> dict[str, Any] | None:
    """Lines per minute as SVG polyline points (x by bucket index, gaps not to scale)."""
    if len(buckets) < 2:
        return None
    peak = max(b.total for b in buckets) or 1
    step = CHART_W / (len(buckets) - 1)

    def points(values: list[int]) -> str:
        return " ".join(
            f"{i * step:.1f},{CHART_H - v / peak * (CHART_H - 4):.1f}" for i, v in enumerate(values)
        )

    return {
        "width": CHART_W,
        "height": CHART_H,
        "total": points([b.total for b in buckets]),
        "errors": points([b.errors for b in buckets]),
        "peak": peak,
        "minutes": len(buckets),
    }
