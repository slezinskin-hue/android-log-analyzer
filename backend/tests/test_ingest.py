import gzip
import zipfile
from pathlib import Path

import pytest

from ala.ingest import detect, detect_lines, expand_inputs, open_text, sniff_encoding
from ala.ingest.source import InputSource, order_rotated
from ala.model import SourceKind

LINE = "12-10 08:00:01.000   100   100 I Tag     : hello\n"
SAMPLES = {
    "threadtime": "12-10 08:00:01.000   100   101 I ActivityManager: Start proc\n",
    "threadtime-uid": "12-10 08:00:01.000  system   100   101 I ActivityManager: Start\n",
    "time": "12-10 08:00:01.000 I/ActivityManager(  100): Start proc\n",
    "brief": "I/ActivityManager(  100): Start proc\n",
    "process": "I(  100) Start proc  (ActivityManager)\n",
    "tag": "I/ActivityManager: Start proc\n",
}


@pytest.mark.parametrize(("fmt", "line"), SAMPLES.items())
def test_detect_line_formats(fmt: str, line: str) -> None:
    d = detect_lines([line] * 20)
    assert (d.kind, d.format) == (SourceKind.LOGCAT, fmt)


@pytest.mark.parametrize(
    "line",
    [
        "2026-12-10 08:00:01.000   100   101 I Tag: year modifier",
        "1765353601.123456   100   101 I Tag: epoch + usec",
        "     5.120   100   101 I Tag: monotonic",
        "12-10 08:00:01.000 +0100   100   101 I Tag: zone",
        "\x1b[38;5;40m12-10 08:00:01.000   100   101 I Tag: color\x1b[0m",
    ],
)
def test_detect_threadtime_modifiers(line: str) -> None:
    assert detect_lines([line] * 10).format == "threadtime"


def test_detect_long() -> None:
    lines = ["[ 12-10 08:00:01.000   100:  101 I/Tag ]", "message", ""] * 10
    assert detect_lines(lines).format == "long"


def test_detect_other_kinds() -> None:
    assert detect_lines(["== dumpstate: 2026-12-10"]).kind is SourceKind.BUGREPORT
    assert detect_lines(["Currently running services:", "  activity"]).kind is SourceKind.DUMPSYS
    assert detect_lines(["[    0.000000] Booting Linux"] * 5).kind is SourceKind.KERNEL
    assert detect_lines(["hello world"] * 5).kind is None
    assert detect_lines([]).kind is None


def test_separators_are_ignored_by_detection() -> None:
    lines = ["--------- beginning of main"] * 50 + [SAMPLES["brief"]] * 5
    assert detect_lines(lines).format == "brief"


@pytest.mark.parametrize(
    ("data", "encoding"),
    [
        (LINE.encode("utf-8"), "utf-8"),
        (b"\xef\xbb\xbf" + LINE.encode("utf-8"), "utf-8-sig"),
        (LINE.encode("utf-16"), "utf-16"),
        (LINE.encode("utf-16-le"), "utf-16-le"),
        (LINE.encode("utf-16-be"), "utf-16-be"),
    ],
)
def test_sniff_encoding(data: bytes, encoding: str) -> None:
    assert sniff_encoding(data) == encoding


def test_utf16_file_with_crlf_is_read_as_lines(tmp_path: Path) -> None:
    path = tmp_path / "ps5.txt"
    path.write_bytes((LINE.replace("\n", "\r\n") * 3).encode("utf-16"))
    src = expand_inputs([path])[0]
    d = detect(src)
    assert d.format == "threadtime"
    with open_text(src, d.encoding) as fh:
        assert fh.read().splitlines() == [LINE.rstrip("\n")] * 3


def test_gz_and_zip(tmp_path: Path) -> None:
    gz = tmp_path / "logcat.txt.gz"
    gz.write_bytes(gzip.compress(LINE.encode()))
    zpath = tmp_path / "logs.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("logs/logcat.txt", LINE)
        zf.writestr("logs/other.txt.gz", gzip.compress(LINE.encode()))
    sources = expand_inputs([gz, zpath])
    assert [s.file_name for s in sources] == ["logcat.txt.gz", "logcat.txt", "other.txt.gz"]
    assert sources[1].name.endswith("logs.zip!logs/logcat.txt")
    for src in sources:
        with open_text(src, "utf-8") as fh:
            assert fh.read() == LINE


def test_directory_expansion_and_rotation_order(tmp_path: Path) -> None:
    for name in ["logcat", "logcat.1", "logcat.2", "logcat.10", "notes.txt"]:
        (tmp_path / name).write_text(LINE)
    names = [s.file_name for s in expand_inputs([tmp_path])]
    assert names[:4] == ["logcat.10", "logcat.2", "logcat.1", "logcat"]
    assert "notes.txt" in names


def test_order_rotated_keeps_unrelated_order() -> None:
    srcs = [InputSource(Path(n)) for n in ["b.txt", "a.txt"]]
    assert order_rotated(srcs) == srcs
