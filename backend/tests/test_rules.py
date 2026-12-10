"""YAML rule engine: parsing and validation, the five rule types, loading and overrides."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from ala.analyzers import AnalysisContext, default_analyzers
from ala.engine import AnalysisResult, analyze
from ala.model import Category, Severity
from ala.rules import RuleAnalyzer, RuleError, load_rule_file, load_rules, parse_rule
from ala.rules.spec import BUILTIN_DIR
from tests.conftest import dedent

RunRules = Callable[..., AnalysisResult]


def rule(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "test.rule",
        "category": "other",
        "severity": "medium",
        "title": "Test rule",
        "match": {"tag": "Demo"},
    }
    base.update(overrides)
    return {k: v for k, v in base.items() if v is not None}


@pytest.fixture
def run_rules(tmp_path: Path) -> Iterator[RunRules]:
    """Run only the given rule dicts on inline log text."""
    results: list[AnalysisResult] = []

    def _run(rules: list[dict[str, Any]], text: str) -> AnalysisResult:
        log = tmp_path / "log.txt"
        log.write_text(dedent(text), encoding="utf-8")
        parsed = [parse_rule(r, "test") for r in rules]
        result = analyze([log], year=2026, analyzers=[RuleAnalyzer(parsed)])
        results.append(result)
        return result

    yield _run
    for r in results:
        r.close()


# -- validation -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (rule(id="Bad Id"), "'id' must be"),
        (rule(type="pattern"), "unknown type"),
        (rule(colour="red"), "unknown key(s) for a match rule: colour"),
        (rule(category="radio"), "unknown category"),
        (rule(severity="urgent"), "unknown severity"),
        (rule(title=None), "missing 'title'"),
        (rule(match={"message": "(unclosed"}), "not a valid regular expression"),
        (rule(match={"message": "x", "where": {"n": ">=1"}}), "not a named group"),
        (rule(match={"tag": "A", "level": "loud"}), "'match.level' must look like"),
        (rule(match={"tag": "A", "colour": "red"}), "unknown key(s) in 'match'"),
        (rule(group_by=["mac"]), "group_by uses 'mac'"),
        (rule(type="threshold", count=">=3"), "needs 'window'"),
        (rule(type="threshold", window="10 parsecs", count=3), "must be a duration"),
        (rule(type="rate", rate={"window": "10s"}), "needs 'max'"),
        (rule(finding=False), "'finding: false' needs 'timeline'"),
        (
            rule(type="sequence", match=None, steps=[{"tag": "A"}]),
            "at least two steps",
        ),
        (
            rule(
                type="sequence",
                match=None,
                steps=[{"tag": "A"}, {"tag": "B", "expect": "absent"}, {"tag": "C"}],
            ),
            "only the last step",
        ),
        (rule(type="absence", match=None, expect={"tag": "A"}), "needs 'after'"),
    ],
)
def test_invalid_rules_are_rejected(data: dict[str, Any], message: str) -> None:
    with pytest.raises(RuleError, match=None) as exc:
        parse_rule(data, "my.yaml")
    assert message in str(exc.value)
    assert str(exc.value).startswith("my.yaml: rule")


def test_valid_rule_defaults() -> None:
    r = parse_rule(rule(match={"tag": ["A", "B*"], "level": ">=W"}))
    assert r.type == "match"
    assert r.category is Category.OTHER
    assert r.severity is Severity.MEDIUM
    assert r.match is not None
    assert r.match.tags == frozenset({"A"})
    assert r.match.tag_globs == ("B*",)
    assert str(r.count) == ">= 1"


def test_every_builtin_rule_loads() -> None:
    rules = load_rules(env=False)
    ids = [r.id for r in rules]
    assert len(ids) == len(set(ids)) >= 30
    assert {r.category for r in rules} >= {
        Category.BLUETOOTH,
        Category.AUDIO,
        Category.CAR,
        Category.POWER,
        Category.THERMAL,
        Category.NETWORK,
    }
    for path in BUILTIN_DIR.glob("*.yaml"):
        assert load_rule_file(path)


# -- match / threshold ------------------------------------------------------------------------


def test_match_groups_by_named_group_and_where(run_rules: RunRules) -> None:
    r = rule(
        title="Slow call to {svc} ({count}x)",
        description="Last: {ms} ms",
        group_by=["svc"],
        match={
            "tag": "Demo",
            "level": ">=W",
            "message": r"slow (?P<svc>\w+) (?P<ms>\d+)ms",
            "where": {"ms": ">=100"},
        },
    )
    res = run_rules(
        [r],
        """
        12-10 10:00:00.000   100   100 W Demo    : slow audio 150ms
        12-10 10:00:01.000   100   100 W Demo    : slow audio 300ms
        12-10 10:00:02.000   100   100 W Demo    : slow audio 50ms
        12-10 10:00:03.000   100   100 I Demo    : slow radio 500ms
        12-10 10:00:04.000   100   100 E Demo    : slow radio 900ms
        """,
    )
    by_sig = {f.signature: f for f in res.session.findings}
    assert set(by_sig) == {"audio", "radio"}  # the 50 ms line fails 'where', the I line 'level'
    f = by_sig["audio"]
    assert f.rule_id == "test.rule"
    assert f.title == "Slow call to audio (2x)"
    assert f.count == 2
    assert "Last: 150 ms" in f.description  # values of the first occurrence
    assert "rule" in f.tags
    assert by_sig["radio"].count == 1


def test_count_condition_on_match_rule(run_rules: RunRules) -> None:
    lines = "".join(f"12-10 10:00:0{i}.000   100   100 I Demo    : tick\n" for i in range(3))
    assert run_rules([rule(count=">=3")], lines).session.findings
    assert not run_rules([rule(count=">=4")], lines).session.findings


def test_threshold_uses_peak_in_sliding_window(run_rules: RunRules) -> None:
    r = rule(type="threshold", title="{peak} in {window}", count=">=3", window="10s")
    spread = """
        12-10 10:00:00.000   100   100 I Demo    : x
        12-10 10:00:20.000   100   100 I Demo    : x
        12-10 10:00:40.000   100   100 I Demo    : x
        """
    assert not run_rules([r], spread).session.findings
    burst = (
        spread
        + "12-10 10:00:45.000   100   100 I Demo    : x\n12-10 10:00:49.000   100   100 I Demo    : x\n"
    )
    (f,) = run_rules([r], burst).session.findings
    assert f.title == "3 in 10 s"
    assert f.count == 5
    assert "Up to 3 occurrences within 10 s (5 in total)" in f.description


def test_tag_globs_and_tagless_rules(run_rules: RunRules) -> None:
    rules = [
        rule(id="t.glob", match={"tag": "android.hardware.audio*"}),
        rule(id="t.any", match={"message": "boom"}),
    ]
    res = run_rules(
        rules,
        """
        12-10 10:00:00.000   100   100 E android.hardware.audio@7.0-impl: oops
        12-10 10:00:01.000   100   100 E Other   : boom
        12-10 10:00:02.000   100   100 E Audio   : nothing
        """,
    )
    assert sorted(f.rule_id for f in res.session.findings) == ["t.any", "t.glob"]


# -- rate -------------------------------------------------------------------------------------


def _ticks(times: list[float], tag: str = "Demo") -> str:
    return "".join(
        f"12-10 10:{int(t // 60):02d}:{t % 60:06.3f}   100   100 I {tag:8}: tick\n" for t in times
    )


def test_rate_max_per_window(run_rules: RunRules) -> None:
    r = rule(type="rate", title="Storm: {peak} per {window}", rate={"window": "10s", "max": 4})
    calm = _ticks([i * 3.0 for i in range(20)])  # ~3-4 per 10 s
    assert not run_rules([r], calm).session.findings
    storm = calm + _ticks([100 + i * 0.5 for i in range(12)])
    (f,) = run_rules([r], storm).session.findings
    assert f.title == "Storm: 12 per 10 s"
    assert "limit 4" in f.description


def test_rate_factor_against_median(run_rules: RunRules) -> None:
    r = rule(type="rate", rate={"window": "10s", "factor": 5})
    base = _ticks([i * 5.0 for i in range(40)])  # 2 per window
    assert not run_rules([r], base).session.findings
    spike = base + _ticks([300 + i * 0.4 for i in range(20)])
    assert run_rules([r], spike).session.findings


# -- sequence ---------------------------------------------------------------------------------


def _sequence(**kw: Any) -> dict[str, Any]:
    steps = [
        {"tag": "Power", "message": r"SUSPEND_ENTER (?P<unit>\w+)"},
        {"tag": "Power", "message": r"SUSPEND_EXIT (?P<unit>\w+)", "within": "60s", **kw},
    ]
    return rule(type="sequence", match=None, title="Seq {unit}", steps=steps, group_by=["unit"])


def test_sequence_present_completes(run_rules: RunRules) -> None:
    res = run_rules(
        [_sequence()],
        """
        12-10 10:00:00.000   100   100 I Power   : SUSPEND_ENTER a
        12-10 10:00:10.000   100   100 I Power   : SUSPEND_EXIT b
        12-10 10:00:30.000   100   100 I Power   : SUSPEND_EXIT a
        12-10 10:05:00.000   100   100 I Power   : SUSPEND_ENTER b
        12-10 10:07:00.000   100   100 I Power   : SUSPEND_EXIT b
        """,
    )
    (f,) = res.session.findings  # b's exit came after 120 s, over the limit
    assert f.title == "Seq a"
    assert f.count == 1
    assert len(f.evidence) == 2


def test_sequence_absent_fires_when_overdue(run_rules: RunRules) -> None:
    res = run_rules(
        [_sequence(expect="absent")],
        """
        12-10 10:00:00.000   100   100 I Power   : SUSPEND_ENTER a
        12-10 10:00:01.000   100   100 I Power   : SUSPEND_ENTER a
        12-10 10:00:30.000   100   100 I Power   : SUSPEND_EXIT a
        12-10 10:01:00.000   100   100 I Power   : SUSPEND_ENTER b
        12-10 10:03:00.000   100   100 I Power   : SUSPEND_EXIT b
        12-10 10:04:00.000   100   100 I Power   : SUSPEND_ENTER c
        12-10 10:06:00.000   100   100 I Other   : the log goes on
        12-10 10:06:30.000   100   100 I Power   : SUSPEND_ENTER d
        12-10 10:06:40.000   100   100 I Other   : the log ends 10 s later
        """,
    )
    # a: exit in time (the repeated enter counts once); b: exit too late; c: never, overdue;
    # d: not yet overdue at the end of the log
    assert sorted(f.title for f in res.session.findings) == ["Seq b", "Seq c"]


def test_sequence_absent_fires_on_reboot(run_rules: RunRules) -> None:
    r = _sequence(expect="absent")
    r["steps"][1]["within"] = "24h"
    res = run_rules(
        [r],
        """
        12-10 10:00:00.000     1     1 I init    : init first stage started!
        12-10 10:00:10.000   100   100 I Power   : SUSPEND_ENTER a
        12-10 10:30:00.000     1     1 I init    : init first stage started!
        12-10 10:30:05.000   100   100 I Other   : new boot
        """,
    )
    assert [f.title for f in res.session.findings] == ["Seq a"]


def test_sequence_and_live_finalize_are_repeatable(tmp_path: Path) -> None:
    log = tmp_path / "log.txt"
    log.write_text(
        dedent(
            """
            12-10 10:00:00.000   100   100 I Power   : SUSPEND_ENTER a
            12-10 10:05:00.000   100   100 I Other   : later
            """
        ),
        encoding="utf-8",
    )
    r = _sequence(expect="absent")
    r["timeline"] = "power"
    analyzer = RuleAnalyzer([parse_rule(r)])
    res = analyze([log], year=2026, analyzers=[analyzer])
    try:
        ctx = AnalysisContext(session=res.session)
        first = analyzer.finalize(ctx)
        second = analyzer.finalize(ctx)
        assert [f.id for f in first] == [f.id for f in second] == ["test.rule:a"]
        assert len(ctx.timeline) == 2  # one event per finalize call, nothing accumulated
    finally:
        res.close()


# -- absence ----------------------------------------------------------------------------------


def test_absence_in_log_and_with_when(run_rules: RunRules) -> None:
    expect = {"tag": "Car", "message": "VHAL ready"}
    plain = rule(type="absence", match=None, expect=expect, after="60s")
    gated = rule(
        id="test.gated",
        type="absence",
        match=None,
        expect=expect,
        when={"tag": "Car", "message": "VHAL starting"},
        after="60s",
    )
    long_log = """
        12-10 10:00:00.000   100   100 I Car     : VHAL starting
        12-10 10:05:00.000   100   100 I Other   : five minutes later
        """
    assert sorted(f.rule_id for f in run_rules([plain, gated], long_log).session.findings) == [
        "test.gated",
        "test.rule",
    ]
    short_log = """
        12-10 10:00:00.000   100   100 I Other   : start
        12-10 10:00:30.000   100   100 I Other   : 30 s
        """
    assert not run_rules([plain], short_log).session.findings
    no_trigger = """
        12-10 10:00:00.000   100   100 I Other   : start
        12-10 10:05:00.000   100   100 I Other   : 5 min
        """
    assert [f.rule_id for f in run_rules([plain, gated], no_trigger).session.findings] == [
        "test.rule"
    ]
    ok = long_log + "12-10 10:05:01.000   100   100 I Car     : VHAL ready\n"
    assert not run_rules([plain, gated], ok).session.findings


def test_absence_per_boot_skips_boots_that_started_before_the_log(run_rules: RunRules) -> None:
    r = rule(
        type="absence",
        match=None,
        title="No boot_completed in boot {boot}",
        expect={"tag": "Boot", "message": "completed"},
        scope="boot",
        after="60s",
    )
    res = run_rules(
        [r],
        """
        12-10 10:00:00.000     1     1 I init    : init first stage started!
        12-10 10:00:30.000   100   100 I Boot    : completed
        12-10 11:00:00.000     1     1 I init    : init first stage started!
        12-10 11:05:00.000   100   100 I Other   : stuck
        """,
    )
    assert [f.title for f in res.session.findings] == ["No boot_completed in boot 1"]
    mid_boot = """
        12-10 09:00:00.000   100   100 I Other   : the log starts in the middle of a boot
        12-10 09:10:00.000   100   100 I Other   : no completion, but its start is not in the log
        """
    assert not run_rules([r], mid_boot).session.findings


# -- timeline ---------------------------------------------------------------------------------


def test_timeline_only_rule(run_rules: RunRules) -> None:
    r = rule(
        title="State {s}",
        finding=False,
        timeline="power",
        match={"tag": "Power", "message": r"state (?P<s>\w+)"},
    )
    res = run_rules(
        [r],
        """
        12-10 10:00:00.000   100   100 I Power   : state ON
        12-10 10:00:01.000   100   100 I Power   : state OFF
        """,
    )
    assert not res.session.findings
    events = [(e.lane, e.kind, e.label) for e in res.session.timeline]
    assert events == [("power", "test.rule", "State ON"), ("power", "test.rule", "State OFF")]


# -- loading, overrides and ALA_RULES ---------------------------------------------------------


def _write(path: Path, rules: list[dict[str, Any]]) -> Path:
    path.write_text(yaml.safe_dump(rules), encoding="utf-8")
    return path


def test_user_rules_override_and_disable_builtin(tmp_path: Path) -> None:
    folder = tmp_path / "private"
    folder.mkdir()
    _write(folder / "a.yaml", [rule(id="audio.underrun", severity="critical")])
    _write(folder / "b.yml", [{"id": "bt.stack_restart", "enabled": False}, rule(id="my.rule")])
    rules = {r.id: r for r in load_rules([folder])}
    assert rules["audio.underrun"].severity is Severity.CRITICAL
    assert rules["audio.underrun"].source.endswith("a.yaml")
    assert "bt.stack_restart" not in rules
    assert "my.rule" in rules
    assert rules["car.vhal.error"].source == "builtin"


def test_env_rules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    f = _write(tmp_path / "env.yaml", [rule(id="env.rule")])
    monkeypatch.setenv("ALA_RULES", str(f))
    assert "env.rule" in {r.id for r in load_rules()}
    assert "env.rule" not in {r.id for r in load_rules(env=False)}
    analyzer = default_analyzers()[-1]
    assert isinstance(analyzer, RuleAnalyzer)
    assert "env.rule" in {r.id for r in analyzer.rules}


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("- id: [unclosed", "invalid YAML"),
        ("id: x", "expected a list of rules"),
        (
            "- {id: a.b, category: other, severity: low, title: T, match: {tag: A}}\n" * 2,
            "defined twice",
        ),
    ],
)
def test_bad_rule_files(tmp_path: Path, content: str, message: str) -> None:
    f = tmp_path / "bad.yaml"
    f.write_text(content, encoding="utf-8")
    with pytest.raises(RuleError, match=message):
        load_rules([f])


def test_missing_rules_path(tmp_path: Path) -> None:
    with pytest.raises(RuleError, match="not found"):
        load_rules([tmp_path / "nope"])


def test_rules_key_and_empty_file(tmp_path: Path) -> None:
    f = tmp_path / "r.yaml"
    f.write_text(yaml.safe_dump({"rules": [rule(id="x.y")]}), encoding="utf-8")
    assert [r.id for r in load_rule_file(f)] == ["x.y"]
    f.write_text("# nothing yet\n", encoding="utf-8")
    assert load_rule_file(f) == []


def test_rate_median_with_huge_span_of_empty_windows(run_rules: RunRules) -> None:
    from ala.rules.engine import _median_with_zeros

    assert _median_with_zeros([], 0) == 0.0
    assert _median_with_zeros([5], 3) == 0.0
    assert _median_with_zeros([1, 3], 2) == 2.0
    assert _median_with_zeros([4, 4, 4], 4) == 4.0
    assert _median_with_zeros([7], 10**12) == 0.0  # no list of 10**12 windows is built
    r = rule(type="rate", rate={"window": "10s", "factor": 5})
    jump = "01-01 00:00:05.000   100   100 I Demo    : rtc not set yet\n" + _ticks(
        [300 + i * 0.3 for i in range(30)]
    )
    assert run_rules([r], jump).session.findings  # finishes fast despite the clock jump
