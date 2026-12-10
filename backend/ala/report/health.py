"""Health score: one number (0–100) for a quick first impression of a log.

Every distinct finding (rule + signature) costs points by severity; repeats of the same
problem add a little more, up to double. The score is ``100 * exp(-points / SCALE)``, so it
never quite reaches 0 and two bad logs can still be told apart. One medium finding gives
about 94, one high about 85, one critical about 66. The score is a summary for triage and
comparing runs, not a verdict: one critical crash matters even if the score stays fair.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

from ala.model import Finding, Severity

PENALTY = {
    Severity.CRITICAL: 25.0,
    Severity.HIGH: 10.0,
    Severity.MEDIUM: 4.0,
    Severity.LOW: 1.0,
    Severity.INFO: 0.0,
}
SCALE = 60.0
GRADES = ((90, "good"), (70, "fair"), (40, "poor"), (0, "bad"))


def finding_penalty(severity: Severity, count: int) -> float:
    """Base penalty, growing with log10 of repeats up to twice the base (at 10+ repeats)."""
    return PENALTY[severity] * (1 + min(1.0, math.log10(max(1, count))))


def health(findings: Iterable[Finding]) -> dict[str, Any]:
    """``{"score": 0..100, "grade": good|fair|poor|bad, "by_category": {category: points}}``."""
    return _score((f.severity, f.count, f.category.value) for f in findings)


def report_health(report: dict[str, Any]) -> dict[str, Any]:
    """Health of report data; computed from its findings for reports saved before it existed."""
    if report.get("health"):
        return dict(report["health"])
    return _score(
        (Severity.parse(f["severity"]), int(f["count"]), str(f["category"]))
        for f in report["findings"]
    )


def _score(items: Iterable[tuple[Severity, int, str]]) -> dict[str, Any]:
    by_category: dict[str, float] = {}
    for severity, count, category in items:
        points = finding_penalty(severity, count)
        if points:
            by_category[category] = by_category.get(category, 0.0) + points
    total = sum(by_category.values())
    score = round(100 * math.exp(-total / SCALE))
    grade = next(name for limit, name in GRADES if score >= limit)
    ranked = sorted(by_category.items(), key=lambda kv: -kv[1])
    return {
        "score": score,
        "grade": grade,
        "by_category": {k: round(v, 1) for k, v in ranked},
    }
