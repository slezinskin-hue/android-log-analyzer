"""Report writers: JSON and a single self-contained HTML file."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from jinja2 import Environment, PackageLoader, select_autoescape

from ala.engine import AnalysisResult
from ala.report.data import report_data
from ala.store import MinuteBucket

CHART_W, CHART_H = 900, 160


def to_json(result: AnalysisResult) -> str:
    return json.dumps(report_data(result, with_lines=True), ensure_ascii=False, indent=2)


def to_html(result: AnalysisResult) -> str:
    env = Environment(
        loader=PackageLoader("ala.report", "templates"),
        autoescape=select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    data = report_data(result, with_lines=True)
    data["generated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    data["chart"] = rate_chart(result.store.per_minute())
    return env.get_template("report.html.j2").render(**data)


def write_report(result: AnalysisResult, path: Path, fmt: str | None = None) -> str:
    """Write a report; the format comes from ``fmt`` or the file extension."""
    fmt = (fmt or path.suffix.lstrip(".") or "html").lower()
    if fmt in ("htm", "html"):
        content, fmt = to_html(result), "html"
    elif fmt == "json":
        content = to_json(result)
    else:
        raise ValueError(f"unknown report format: {fmt} (use html or json)")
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
