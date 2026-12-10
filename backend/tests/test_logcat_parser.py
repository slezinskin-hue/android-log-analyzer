from hypothesis import given, settings
from hypothesis import strategies as st

from ala.model import Level, LogBuffer
from ala.parsers.logcat import SUPPORTED_FORMATS, LogcatParser, ParseStats


def parse(text: str, fmt: str) -> tuple[list, ParseStats]:  # type: ignore[type-arg]
    stats = ParseStats()
    entries = list(LogcatParser().parse(text.splitlines(), "f.txt", fmt, stats))
    return entries, stats


def test_threadtime_fields() -> None:
    [e], _ = parse("12-10 08:00:21.731  1488  1510 E AndroidRuntime: boom: bang", "threadtime")
    assert (e.ts_raw, e.pid, e.tid, e.level, e.tag, e.message) == (
        "12-10 08:00:21.731",
        1488,
        1510,
        Level.ERROR,
        "AndroidRuntime",
        "boom: bang",
    )
    assert e.line_no == 1


def test_threadtime_padded_tag_and_empty_message() -> None:
    entries, _ = parse(
        "12-10 08:00:01.000     0     0 I init    : started\n"
        "12-10 08:00:01.000     0     0 I Tag:\n"
        "12-10 08:00:01.000     0     0 I My:Tag: colon in tag",
        "threadtime",
    )
    assert [(e.tag, e.message) for e in entries] == [
        ("init", "started"),
        ("Tag", ""),
        ("My:Tag", "colon in tag"),
    ]


def test_threadtime_uid() -> None:
    [e], _ = parse("12-10 08:00:01.000  u0_a51  1420  1420 D Launcher: x", "threadtime-uid")
    assert (e.uid, e.pid, e.tid) == ("u0_a51", 1420, 1420)


def test_time_brief_process_tag() -> None:
    [t], _ = parse("12-10 08:00:01.000 W/Bt Stack( 1100): link lost", "time")
    assert (t.ts_raw, t.level, t.tag, t.pid, t.message) == (
        "12-10 08:00:01.000",
        Level.WARN,
        "Bt Stack",
        1100,
        "link lost",
    )
    [b], _ = parse("E/Audio(  42): underrun", "brief")
    assert (b.ts_raw, b.tag, b.pid, b.message) == ("", "Audio", 42, "underrun")
    [p], _ = parse("I(  815) Start proc 1420  (ActivityManager)", "process")
    assert (p.tag, p.pid, p.message) == ("ActivityManager", 815, "Start proc 1420")
    [g], _ = parse("F/DEBUG: *** ***", "tag")
    assert (g.tag, g.pid, g.level, g.message) == ("DEBUG", None, Level.FATAL, "*** ***")


def test_separators_set_buffer() -> None:
    entries, stats = parse(
        "--------- beginning of main\n"
        "12-10 08:00:01.000   1   1 I A: x\n"
        "--------- switch to crash\n"
        "12-10 08:00:02.000   1   1 E B: y",
        "threadtime",
    )
    assert [e.buffer for e in entries] == [LogBuffer.MAIN, LogBuffer.CRASH]
    assert stats.separators == 2


def test_grouping_and_continuation() -> None:
    entries, stats = parse(
        "12-10 08:00:21.731  1488  1488 E AndroidRuntime: FATAL EXCEPTION: main\n"
        "12-10 08:00:21.731  1488  1488 E AndroidRuntime: \tat a.b.C.d(C.java:1)\n"
        "garbage continuation line\n"
        "\n"
        "12-10 08:00:21.732  1488  1488 E AndroidRuntime: next call",
        "threadtime",
    )
    assert [e.message for e in entries] == [
        "FATAL EXCEPTION: main",
        "\tat a.b.C.d(C.java:1)",
        "garbage continuation line",
        "next call",
    ]
    groups = [e.group_id for e in entries]
    assert groups[0] == groups[1] == groups[2] != groups[3]
    assert entries[2].line_no == 3 and entries[2].tag == "AndroidRuntime"
    assert (stats.parsed, stats.continuation, stats.skipped) == (3, 1, 1)


def test_leading_garbage_is_skipped() -> None:
    entries, stats = parse("adb: waiting for device\n12-10 08:00:01.000 1 1 I A: x", "threadtime")
    assert len(entries) == 1 and stats.skipped == 1


def test_ansi_colors_stripped() -> None:
    [e], _ = parse("\x1b[38;5;196m12-10 08:00:01.000   1   1 E Tag: red\x1b[0m", "threadtime")
    assert e.message == "red"


def test_long_format() -> None:
    text = (
        "--------- beginning of main\n"
        "[ 12-10 08:00:01.000  1200: 0x4b2 E/AndroidRuntime ]\n"
        "FATAL EXCEPTION: main\n"
        "Process: com.x, PID: 1200\n"
        "\n"
        "[ 12-10 08:00:02.000  1200: 1200 I/Other ]\n"
        "single\n"
    )
    entries, stats = parse(text, "long")
    assert [(e.tag, e.tid, e.message, e.line_no) for e in entries] == [
        ("AndroidRuntime", 0x4B2, "FATAL EXCEPTION: main", 3),
        ("AndroidRuntime", 0x4B2, "Process: com.x, PID: 1200", 4),
        ("Other", 1200, "single", 7),
    ]
    assert entries[0].group_id == entries[1].group_id != entries[2].group_id
    assert stats.parsed == 3


def test_group_ids_unique_across_files() -> None:
    parser = LogcatParser()
    line = ["12-10 08:00:01.000   1   1 I A: x"]
    a = next(iter(parser.parse(line, "a", "threadtime")))
    b = next(iter(parser.parse(line, "b", "threadtime")))
    assert a.group_id != b.group_id


@settings(max_examples=200, deadline=None)
@given(
    st.lists(
        st.text(alphabet=st.characters(blacklist_categories=["Cs"]), max_size=80), max_size=30
    ),
    st.sampled_from(SUPPORTED_FORMATS),
)
def test_parser_never_crashes(lines: list[str], fmt: str) -> None:
    stats = ParseStats()
    entries = list(LogcatParser().parse(lines, "f", fmt, stats))
    assert stats.lines_total == len(lines)
    assert len(entries) <= len(lines)
