"""Compare two test runs test by test, and link failures to findings from their logs."""

from __future__ import annotations

from collections import Counter
from pathlib import PurePath
from typing import Any

from ala.testlab.results import PASSING, TestRun, failure_key

# Order in which the rows are shown.
STATUSES = ("new_failure", "fixed", "still_failing", "new_test", "removed")


def _statuses(run: TestRun) -> dict[str, tuple[str, str, str, str]]:
    """key -> (status, module, abi, "Class#method")."""
    out = {}
    for m in run.modules:
        for name, status in m.tests.items():
            case, _, test = name.rpartition("#")
            out[failure_key(m.name, m.abi, case, test)] = (status, m.name, m.abi, name)
    return out


def compare_runs(base: TestRun, new: TestRun) -> dict[str, Any]:
    """Rows for every test that changed (or still fails), plus counts per change."""
    a, b = _statuses(base), _statuses(new)
    messages = {f.key: f.message for f in new.failures}
    messages_base = {f.key: f.message for f in base.failures}
    rows = []
    for key in sorted(a.keys() | b.keys()):
        old, cur = a.get(key), b.get(key)
        if old is None and cur is not None:
            change = "new_test" if cur[0] in PASSING else "new_failure"
        elif cur is None and old is not None:
            change = "removed"
        elif old is not None and cur is not None:
            was_ok, is_ok = old[0] in PASSING, cur[0] in PASSING
            if was_ok and not is_ok:
                change = "new_failure"
            elif not was_ok and is_ok:
                change = "fixed"
            elif not was_ok and not is_ok:
                change = "still_failing"
            else:
                continue
        else:
            continue
        ref = cur or old
        assert ref is not None
        rows.append(
            {
                "change": change,
                "module": ref[1],
                "abi": ref[2],
                "test": ref[3],
                "base_status": old[0] if old else None,
                "new_status": cur[0] if cur else None,
                "message": messages.get(key) or messages_base.get(key) or "",
            }
        )
    rows.sort(key=lambda r: (STATUSES.index(r["change"]), r["module"], r["test"]))
    counts = Counter(r["change"] for r in rows)
    return {
        "summary": {s: counts.get(s, 0) for s in STATUSES},
        "rows": rows,
        "base": {"summary": base.summary, "suite": base.suite, "build": base.build},
        "new": {"summary": new.summary, "suite": new.suite, "build": new.build},
    }


def link_findings(run: TestRun, report: dict[str, Any] | None) -> dict[str, list[dict[str, Any]]]:
    """Failure key -> findings whose evidence comes from that failure's stored logs."""
    if not report:
        return {}
    by_file: dict[str, list[str]] = {}
    for f in run.failures:
        for lf in f.logs:
            if lf.stored:
                by_file.setdefault(lf.stored, []).append(f.key)
    out: dict[str, list[dict[str, Any]]] = {}
    for finding in report.get("findings", []):
        keys: set[str] = set()
        for ev in finding.get("evidence", []):
            source = str(ev.get("source_file", ""))
            name = PurePath(source.split("!")[0].replace("\\", "/")).name
            keys.update(by_file.get(name, []))
        for key in keys:
            out.setdefault(key, []).append(
                {
                    "id": finding["id"],
                    "rule_id": finding["rule_id"],
                    "severity": finding["severity"],
                    "title": finding["title"],
                }
            )
    return out
