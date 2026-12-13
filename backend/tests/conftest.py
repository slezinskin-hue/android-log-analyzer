from __future__ import annotations

import textwrap
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from ala.engine import AnalysisResult, analyze

FIXTURES = Path(__file__).parent / "fixtures"

RunLog = Callable[..., AnalysisResult]


@pytest.fixture(autouse=True)
def _no_user_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests see only the built-in rules, whatever ALA_RULES says on this machine."""
    # setenv (not delenv) so that a value set by the CLI's --rules is undone after the test
    monkeypatch.setenv("ALA_RULES", "")


@pytest.fixture(autouse=True)
def _isolated_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Sessions and test runs go to a temporary ALA_HOME, never the user's ~/.ala."""
    monkeypatch.setenv("ALA_HOME", str(tmp_path / "ala-home"))


@pytest.fixture(autouse=True)
def _isolated_known_problems(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The web API's known-problems file lives in the test's temp folder, not in ~/.ala."""
    monkeypatch.setenv("ALA_BASELINE", str(tmp_path / "known.yaml"))


def dedent(text: str) -> str:
    return textwrap.dedent(text).lstrip("\n")


@pytest.fixture
def run_log(tmp_path: Path) -> Iterator[RunLog]:
    """Analyze inline log text: ``run_log(text, name="x.txt", year=2026)``."""
    results: list[AnalysisResult] = []

    def _run(text: str, name: str = "log.txt", year: int | None = 2026) -> AnalysisResult:
        path = tmp_path / name
        path.write_text(dedent(text), encoding="utf-8")
        result = analyze([path], year=year)
        results.append(result)
        return result

    yield _run
    for r in results:
        r.close()
