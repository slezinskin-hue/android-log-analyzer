"""End-to-end: every logcat fixture against its expected findings in ``tests/golden``.

Regenerate after an intended change with ``ALA_UPDATE_GOLDEN=1 pytest tests/test_golden.py``
and review the diff.
"""

import json
import os
from pathlib import Path

import pytest

from ala.engine import analyze

FIXTURES = Path(__file__).parent / "fixtures" / "logcat"
GOLDEN = Path(__file__).parent / "golden"


def _projection(path: Path) -> dict[str, object]:
    result = analyze([path], year=2026)
    try:
        s = result.session
        return {
            "format": s.inputs[0].format,
            "entries": s.entry_count,
            "boots": s.boot_count,
            "findings": [
                {
                    "rule_id": f.rule_id,
                    "severity": f.severity.name.lower(),
                    "title": f.title,
                    "signature": f.signature,
                    "count": f.count,
                    "process": f.process,
                    "evidence": [f"{e.start_line}-{e.end_line}" for e in f.evidence],
                }
                for f in s.findings
            ],
        }
    finally:
        result.close()


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.txt")), ids=lambda p: p.stem)
def test_golden(path: Path) -> None:
    actual = _projection(path)
    golden = GOLDEN / f"{path.stem}.json"
    if os.environ.get("ALA_UPDATE_GOLDEN") or not golden.exists():
        golden.write_text(json.dumps(actual, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    expected = json.loads(golden.read_text(encoding="utf-8"))
    assert actual == expected
