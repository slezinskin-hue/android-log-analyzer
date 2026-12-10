import pytest

from ala.model import (
    Category,
    Evidence,
    Finding,
    Level,
    LogEntry,
    Session,
    Severity,
)


def _finding(**overrides: object) -> Finding:
    base: dict[str, object] = {
        "rule_id": "crash.java",
        "category": Category.CRASH,
        "severity": Severity.HIGH,
        "title": "NullPointerException in com.example.app",
        "signature": "java.lang.NullPointerException@MainActivity.onCreate",
    }
    base.update(overrides)
    return Finding(**base)  # type: ignore[arg-type]


class TestLevel:
    @pytest.mark.parametrize(
        ("char", "level"),
        [("V", Level.VERBOSE), ("d", Level.DEBUG), ("E", Level.ERROR), ("A", Level.FATAL)],
    )
    def test_from_char(self, char: str, level: Level) -> None:
        assert Level.from_char(char) is level

    def test_from_char_unknown(self) -> None:
        with pytest.raises(ValueError, match="unknown log level"):
            Level.from_char("X")

    def test_ordering_and_roundtrip(self) -> None:
        assert Level.ERROR > Level.WARN > Level.INFO
        assert all(Level.from_char(lvl.char) is lvl for lvl in Level)


class TestSeverity:
    def test_parse(self) -> None:
        assert Severity.parse(" High ") is Severity.HIGH

    def test_parse_unknown(self) -> None:
        with pytest.raises(ValueError, match="expected one of"):
            Severity.parse("urgent")


class TestEvidence:
    def test_invalid_range(self) -> None:
        with pytest.raises(ValueError, match="invalid line range"):
            Evidence("logcat.txt", 10, 5)


class TestFinding:
    def test_id_is_stable(self) -> None:
        assert _finding().id == _finding().id

    def test_rejects_bad_count_and_time_order(self) -> None:
        with pytest.raises(ValueError, match="count"):
            _finding(count=0)
        with pytest.raises(ValueError, match="earlier"):
            _finding(first_ts_ns=10, last_ts_ns=5)

    def test_merge(self) -> None:
        a = _finding(first_ts_ns=100, last_ts_ns=200, evidence=[Evidence("f", 1, 3)])
        b = _finding(
            severity=Severity.CRITICAL,
            count=2,
            first_ts_ns=50,
            last_ts_ns=150,
            evidence=[Evidence("f", 1, 3), Evidence("f", 10, 12)],
        )
        a.merge(b)
        assert a.count == 3
        assert a.severity is Severity.CRITICAL
        assert (a.first_ts_ns, a.last_ts_ns) == (50, 200)
        assert a.evidence == [Evidence("f", 1, 3), Evidence("f", 10, 12)]

    def test_merge_different_problem(self) -> None:
        with pytest.raises(ValueError, match="cannot merge"):
            _finding().merge(_finding(signature="other"))


def test_session_findings_at_least() -> None:
    low = _finding(signature="a", severity=Severity.LOW)
    high = _finding(signature="b", severity=Severity.HIGH, count=5)
    crit = _finding(signature="c", severity=Severity.CRITICAL)
    session = Session(id="s1", findings=[low, high, crit])
    assert session.findings_at_least(Severity.HIGH) == [crit, high]


def test_log_entry_defaults() -> None:
    e = LogEntry(
        ts_raw="12-10 15:20:10.123",
        level=Level.INFO,
        tag="ActivityManager",
        message="Start proc",
        source_file="logcat.txt",
        line_no=1,
    )
    assert e.ts_ns is None
    assert e.process is None
