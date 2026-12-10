"""Anonymization: patterns, consistent pseudonyms, the CLI and anonymized reports."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ala.anonymize import KINDS, Anonymizer
from ala.cli import app
from tests.conftest import FIXTURES

runner = CliRunner()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("state 00:11:22:AA:BB:01: CONNECTING", "state 02:00:00:00:00:01: CONNECTING"),
        (
            "bssid=00:11:22:aa:bb:01 and aa-bb-cc-dd-ee-01",
            "bssid=02:00:00:00:00:01 and 02-00-00-00-00-02",
        ),
        (
            "broadcast ff:ff:ff:ff:ff:ff any 00:00:00:00:00:00",
            "broadcast ff:ff:ff:ff:ff:ff any 00:00:00:00:00:00",
        ),
        (
            "ipv6-ish ab:cd:ef:01:23:45:67 time 12:34:56.789",
            "ipv6-ish ab:cd:ef:01:23:45:67 time 12:34:56.789",
        ),
        (
            "ip=192.168.1.20 lo 127.0.0.1 mask 255.255.255.0",
            "ip=192.0.2.1 lo 127.0.0.1 mask 255.255.255.0",
        ),
        ("mail jan.kowalski@mail.example.", "mail user1@example.com."),
        ("call +48 000 111 222 then tel:+48000111222", "call +00000000001 then tel:+00000000001"),
        (
            "contact number=500111222 uptime 123456789012",
            "contact number=000000001 uptime 123456789012",
        ),
        (
            "IMEI: 490154203237518 imsi=001010123456789",
            "IMEI: 000000000000001 imsi=000000000000002",
        ),
        ("[ro.serialno]: [R58M12ABCDE]", "[ro.serialno]: [SERIAL000001]"),
        (
            "vin WVWZZZ1JZXW000001 id ABCDEFGHJKLMNPRST",
            "vin ANONVIN0000000001 id ABCDEFGHJKLMNPRST",
        ),
        ('CONNECTED ssid="Example Home" id=1', 'CONNECTED ssid="ssid-1" id=1'),
        (
            "Location[gps 52.229675,21.012230 acc=5] lat=52.2297",
            "Location[gps 0.000000,0.000000 acc=5] lat=0.000000",
        ),
        (
            "Start proc 1500:com.android.bluetooth/1002 pid 1500",
            "Start proc 1500:com.android.bluetooth/1002 pid 1500",
        ),
    ],
)
def test_patterns(text: str, expected: str) -> None:
    assert Anonymizer().text(text) == expected


def test_pseudonyms_are_consistent_and_counted() -> None:
    a = Anonymizer()
    first = a.text("dev 00:11:22:AA:BB:01 ip 10.0.0.7")
    second = a.text("again 00:11:22:aa:bb:01, other 00:11:22:AA:BB:02, ip 10.0.0.7")
    assert first == "dev 02:00:00:00:00:01 ip 192.0.2.1"
    assert second == "again 02:00:00:00:00:01, other 02:00:00:00:00:02, ip 192.0.2.1"
    assert a.summary() == {"mac": (2, 3), "ip": (1, 2)}
    assert a.mapping["mac"]["00:11:22:aa:bb:01"] == "02:00:00:00:00:01"


def test_keep_kinds_and_nested_data() -> None:
    a = Anonymizer(kinds=frozenset(KINDS) - {"ip"})
    data = {"title": "BT 00:11:22:AA:BB:01", "lines": ["ip 10.0.0.7"], "count": 3, "t": ("a@b.io",)}
    assert a.data(data) == {
        "title": "BT 02:00:00:00:00:01",
        "lines": ["ip 10.0.0.7"],
        "count": 3,
        "t": ("user1@example.com",),
    }
    with pytest.raises(ValueError, match="unknown kind"):
        Anonymizer(kinds=frozenset({"names"}))


def test_cli_single_file_and_map(tmp_path: Path) -> None:
    src = tmp_path / "in.txt"
    src.write_text(
        "12-10 10:00:00.000  1500  1560 I Bt: connect 00:11:22:AA:BB:01\n"
        "12-10 10:00:01.000  1500  1560 I Bt: mail a.b@example.org ip 10.1.2.3\n",
        encoding="utf-8",
    )
    out = tmp_path / "out.txt"
    mapping = tmp_path / "map.json"
    res = runner.invoke(
        app,
        ["anonymize", str(src), "-o", str(out), "--keep", "ip", "--map", str(mapping)],
        env={"COLUMNS": "400"},
    )
    assert res.exit_code == 0, res.output
    text = out.read_text(encoding="utf-8")
    assert "00:11:22:AA" not in text and "02:00:00:00:00:01" in text
    assert "user1@example.com" in text and "10.1.2.3" in text  # ip kept
    assert json.loads(mapping.read_text(encoding="utf-8"))["mac"] == {
        "00:11:22:aa:bb:01": "02:00:00:00:00:01"
    }
    assert "keep it private" in res.output.replace("\n", "")  # rich wraps at its own width
    assert runner.invoke(app, ["anonymize", str(src), "-o", str(src)]).exit_code == 2
    assert (
        runner.invoke(app, ["anonymize", str(src), "-o", str(out), "--keep", "names"]).exit_code
        == 2
    )


def test_cli_folder_and_zip_keep_structure(tmp_path: Path) -> None:
    import zipfile

    logs = tmp_path / "logs"
    (logs / "sub").mkdir(parents=True)
    (logs / "a.txt").write_text("ip 10.0.0.1\n", encoding="utf-8")
    (logs / "sub" / "b.txt").write_text("ip 10.0.0.1 again\n", encoding="utf-8")
    (logs / "bin.dat").write_bytes(b"\x00\x01\x02binary")
    archive = tmp_path / "bugreport.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("FS/data/anr/anr_1", "pid 1 ip 10.0.0.2\n")
    out = tmp_path / "out"
    res = runner.invoke(app, ["anonymize", str(logs), str(archive), "-o", str(out)])
    assert res.exit_code == 0, res.output
    assert (out / "a.txt").read_text(encoding="utf-8") == "ip 192.0.2.1\n"
    assert (out / "sub" / "b.txt").read_text(encoding="utf-8") == "ip 192.0.2.1 again\n"
    assert (out / "bugreport" / "FS" / "data" / "anr" / "anr_1").read_text(
        encoding="utf-8"
    ) == "pid 1 ip 192.0.2.2\n"
    assert not (out / "bin.dat").exists()
    assert "Skipped (not text)" in res.output


def test_analyze_anonymized_reports(tmp_path: Path) -> None:
    log = tmp_path / "log.txt"
    log.write_text(
        "12-10 10:00:00.000  1500  1560 I A2dpSinkStateMachine: Connection state 00:11:22:AA:BB:01: CONNECTING->DISCONNECTED\n",
        encoding="utf-8",
    )
    js, html = tmp_path / "r.json", tmp_path / "r.html"
    for target in (js, html):
        res = runner.invoke(
            app, ["analyze", str(log), "--year", "2026", "-o", str(target), "--anonymize"]
        )
        assert res.exit_code == 0, res.output
        content = target.read_text(encoding="utf-8")
        assert "00:11:22:AA" not in content and "02:00:00:00:00:01" in content
    assert "Masked" in res.output
    plain = runner.invoke(app, ["analyze", str(log), "--year", "2026", "-o", str(js)])
    assert plain.exit_code == 0
    assert "00:11:22:AA:BB:01" in js.read_text(encoding="utf-8")


def test_fixture_privacy_guard_still_holds_for_output(tmp_path: Path) -> None:
    out = tmp_path / "aaos.txt"
    res = runner.invoke(
        app, ["anonymize", str(FIXTURES / "logcat" / "threadtime_aaos.txt"), "-o", str(out)]
    )
    assert res.exit_code == 0, res.output
    assert out.read_text(encoding="utf-8").count("\n") == 45
