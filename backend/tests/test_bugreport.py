import zipfile
from pathlib import Path

import pytest

from ala.engine import analyze
from ala.model import Severity, SourceKind
from ala.parsers.anr import parse_traces
from ala.parsers.bugreport import index_bugreport
from ala.parsers.kernel import parse_dmesg
from ala.parsers.tombstone import parse_tombstone
from tests.conftest import RunLog

BR = Path(__file__).parent / "fixtures" / "bugreport"
MAIN = BR / "bugreport-demo.txt"
ANR_FILE = "anr_2026-12-10-10-00-30-700"


def make_zip(tmp_path: Path) -> Path:
    z = tmp_path / "bugreport-demo_ivi-AP1A-2026-12-10-10-05-00.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.write(MAIN, "bugreport-demo_ivi-AP1A-2026-12-10-10-05-00.txt")
        zf.writestr("main_entry.txt", "bugreport-demo_ivi-AP1A-2026-12-10-10-05-00.txt")
        zf.writestr("version.txt", "2.0")
        zf.write(BR / "tombstone_00", "FS/data/tombstones/tombstone_00")
        zf.write(BR / "tombstone_01", "FS/data/tombstones/tombstone_01")
        zf.write(BR / ANR_FILE, f"FS/data/anr/{ANR_FILE}")
        zf.writestr("proto/activity.proto", bytes(range(256)))
        zf.writestr("visible_windows.zip", b"PK\x03\x04")
    return z


def test_index_sections() -> None:
    index = index_bugreport(MAIN.read_text(encoding="utf-8").splitlines())
    assert index.info["dumpstate_time"] == "2026-12-10 10:05:00"
    assert index.info["build_fingerprint"].startswith("example/demo_ivi")
    assert [(s.kind, s.title) for s in index.sections] == [
        ("other", "UPTIME"),
        ("logcat", "SYSTEM LOG"),
        ("logcat", "EVENT LOG"),
        ("kernel", "KERNEL LOG"),
        ("props", "SYSTEM PROPERTIES"),
        ("dumpsys", "DUMPSYS CRITICAL"),
        ("dumpsys", "DUMPSYS"),
        ("anr", "VM TRACES AT LAST ANR"),
    ]
    logcat = index.sections[1]
    lines = MAIN.read_text(encoding="utf-8").splitlines()
    assert lines[logcat.start_line - 1] == "--------- beginning of main"
    assert lines[logcat.end_line - 1].startswith("12-10 10:04:00.000")


def test_dmesg_formats() -> None:
    lines = [
        (1, "<3>[  120.500000] INFO: task kworker/2:1:123 blocked for more than 120 seconds."),
        (2, "[    0.000000] Booting Linux"),
        (3, "<4>[Thu Dec 10 10:00:00 2026] thermal: critical temperature reached"),
        (4, "not a kernel line"),
    ]
    a, b, c = parse_dmesg(lines, "dmesg.txt")
    assert (a.level.char, a.ts_raw, a.message) == (
        "E",
        "",
        "[  120.500000] INFO: task kworker/2:1:123 blocked for more than 120 seconds.",
    )
    assert b.level.char == "I" and b.tag == "kernel"
    assert (c.level.char, c.ts_raw) == ("W", "2026-12-10 10:00:00.000")


def test_tombstone_parser() -> None:
    t = parse_tombstone((BR / "tombstone_00").read_text(encoding="utf-8"), "t0")
    assert t is not None
    assert (t.pid, t.tid, t.name, t.thread, t.signal, t.addr) == (
        2500,
        2510,
        "com.example.audio",
        "AudioTrack",
        "SIGSEGV",
        "0x0000000000000008",
    )
    assert t.time == "2026-12-10 10:02:10.150" and t.ts_ns is not None
    assert t.frames[0][1] == "Mixer::mix(float*, int)"
    assert (t.first_line, t.last_line) == (1, 17)
    assert parse_tombstone("hello\nworld", "x") is None


def test_traces_parser_and_deadlock() -> None:
    [proc] = parse_traces((BR / ANR_FILE).read_text(encoding="utf-8"), "anr", 10)
    assert (proc["pid"], proc["process"], proc["time"]) == (
        1600,
        "com.example.nav",
        "2026-12-10 10:00:30.700",
    )
    main = proc["main"]
    assert main["state"] == "Blocked" and main["held_by"] == 12 and main["sys_tid"] == 1600
    assert main["frames"][0] == "com.example.nav.MapRenderer.draw(MapRenderer.java:88)"
    assert proc["deadlock"] == ["main", "TileLoader"]
    binder = next(t for t in proc["threads"] if t["tid"] == 8)
    assert binder["state"] == "Native" and "libc.so (__ioctl+12)" in binder["frames"][0]
    # no cycle when the holder is not waiting for main
    text = (
        (BR / ANR_FILE).read_text(encoding="utf-8").replace("held by thread 1", "held by thread 99")
    )
    assert parse_traces(text, "anr")[0]["deadlock"] is None


def test_bugreport_zip_end_to_end(tmp_path: Path) -> None:
    result = analyze([make_zip(tmp_path)])
    try:
        s = result.session
        kinds = [(Path(i.path.split("!")[-1]).name, i.kind) for i in s.inputs]
        assert kinds == [
            ("bugreport-demo_ivi-AP1A-2026-12-10-10-05-00.txt", SourceKind.BUGREPORT),
            ("tombstone_00", SourceKind.TOMBSTONE),
            ("tombstone_01", SourceKind.TOMBSTONE),
            (ANR_FILE, SourceKind.ANR_TRACES),
        ]
        assert (s.device.model, s.device.android_version, s.device.timezone) == (
            "Demo IVI",
            "14",
            "Europe/Warsaw",
        )
        assert s.device.kernel_version and s.device.kernel_version.startswith("Linux version 5.15")
        assert s.boot_count == 1 and not s.clock_jumps  # main/system/events merged in time order
        assert s.boots[0].enable_screen_ms == 25000

        found = {f.title: f for f in s.findings}
        audio = found[
            "Native crash com.example.audio: SIGSEGV in libdemoaudio.so (Mixer::mix(float*, int))"
        ]
        assert audio.count == 1  # libc line + tombstone = one crash
        assert {Path(e.source_file.split("!")[-1]).name for e in audio.evidence} == {
            "bugreport-demo_ivi-AP1A-2026-12-10-10-05-00.txt",
            "tombstone_00",
        }
        camera = next(f for f in s.findings if "camera.provider" in f.title)
        assert camera.severity is Severity.CRITICAL and "CHECK failed" in camera.description

        anr = found["ANR in com.example.nav: Input dispatching timed out"]
        assert "Main thread at the ANR (2026-12-10 10:00:30.700): Blocked" in anr.description
        assert 'held by "TileLoader" (tid 12)' in anr.description
        assert "3 low-memory kills in the 30 s before" in anr.description
        assert anr.hint and anr.hint.startswith("The main thread is blocked on a lock")
        deadlock = found["Deadlock in com.example.nav: main ↔ TileLoader"]
        assert deadlock.id in anr.related and anr.id in deadlock.related
        assert len([f for f in s.findings if f.rule_id == "anr"]) == 1  # AM + am_anr + 2 traces

        rules = {f.rule_id for f in s.findings}
        assert {
            "kernel.hung_task",
            "kernel.oom_kill",
            "kernel.warning",
            "init.service_crash",
        } <= rules
        assert "dumpsys.cpuinfo.high_cpu" in rules
        services = [d.service for d in s.dumpsys]
        assert {"cpuinfo", "meminfo", "UPTIME (uptime)", "SYSTEM PROPERTIES (getprop)"} <= set(
            services
        )
        lanes = [e.lane for e in s.timeline]
        assert lanes.count("crash") == 3 and lanes.count("memory") == 3
    finally:
        result.close()


@pytest.mark.parametrize(
    ("line", "rule", "severity"),
    [
        (
            "<0>[ 99.000000] Kernel panic - not syncing: Fatal exception",
            "kernel.panic",
            Severity.CRITICAL,
        ),
        (
            "<1>[ 9.0] Unable to handle kernel NULL pointer dereference at virtual address 0",
            "kernel.oops",
            Severity.CRITICAL,
        ),
        (
            "<0>[ 9.0] watchdog: BUG: soft lockup - CPU#3 stuck for 23s! [kworker:12]",
            "kernel.lockup",
            Severity.HIGH,
        ),
        ("<3>[ 9.0] BUG: scheduling while atomic: foo/1/0x00000002", "kernel.bug", Severity.HIGH),
        (
            "<2>[ 9.0] thermal thermal_zone3: critical temperature reached, shutting down",
            "kernel.thermal",
            Severity.HIGH,
        ),
        (
            "<3>[ 9.0] EXT4-fs error (device dm-5): ext4_find_entry:1455",
            "kernel.storage",
            Severity.MEDIUM,
        ),
        ("<3>[ 9.0] mmc0: Timeout waiting for hardware interrupt.", None, None),
    ],
)
def test_kernel_rules(
    tmp_path: Path, line: str, rule: str | None, severity: Severity | None
) -> None:
    f = tmp_path / "dmesg.txt"
    f.write_text("<6>[ 0.000000] Booting Linux\n" + line + "\n", encoding="utf-8")
    result = analyze([f])
    try:
        found = [x for x in result.session.findings if x.rule_id.startswith(("kernel.", "init."))]
        if rule is None:
            assert found == []
        else:
            [x] = found
            assert (x.rule_id, x.severity) == (rule, severity)
    finally:
        result.close()


def test_init_service_crash_from_logcat(run_log: RunLog) -> None:
    r = run_log(
        """
        12-10 10:00:00.000     1     1 E init    : Service 'vendor.demo.sensors' (pid 900) crashed 4 times in 4 minutes
        12-10 10:00:10.000     1     1 I init    : Service 'vendor.demo.gnss' (pid 910) exited with status 1
        """
    )
    titles = sorted(f.title for f in r.session.findings if f.rule_id == "init.service_crash")
    assert titles == [
        "Native service vendor.demo.gnss exited with status 1",
        "Native service vendor.demo.sensors crashed",
    ]


def test_reboot_context(run_log: RunLog) -> None:
    from tests.conftest import FIXTURES

    text = (FIXTURES / "logcat" / "threadtime_multiboot.txt").read_text(encoding="utf-8")
    r = run_log(text, name="multiboot.txt")
    findings = {f.rule_id: f for f in r.session.findings}
    reboot = findings["boot.reboot"]
    assert "Before boot #1: Watchdog killed system_server" in reboot.description
    assert findings["system.watchdog"].id in reboot.related
    assert findings["system.framework_restart"].id in findings["system.watchdog"].related
    loop = findings["process.restart_loop"]
    assert findings["crash.java"].id in loop.related


REPORTER_HEADER = """*** *** *** *** *** *** *** *** *** *** *** *** *** *** *** ***
Tombstone maker: 'crash-reporter 1.0'
Crash type: '{kind}'
Crash time: '2026-12-10T10:20:30.250+0100'
App ID: 'com.example.app'
Build fingerprint: 'example/demo/demo:14/AP1A/1:user/release-keys'
"""


def _report(tmp_path: Path, name: str, kind: str, body: str) -> Path:
    f = tmp_path / name
    f.write_text(REPORTER_HEADER.format(kind=kind) + body, encoding="utf-8")
    return f


def test_crash_reporter_native_java_and_anr(tmp_path: Path) -> None:
    native = _report(
        tmp_path,
        "native.txt",
        "native",
        "pid: 3000, tid: 3001, name: Worker  >>> com.example.app <<<\n"
        "signal 11 (SIGSEGV), code 1 (SEGV_MAPERR), fault addr 0x0\n"
        "backtrace:\n"
        "    #00 pc 0000000000001000  /data/app/lib/arm64/libapp.so (crash_here+8)\n",
    )
    java = _report(
        tmp_path,
        "java.txt",
        "java",
        "pid: 3100, tid: 3100, name: main  >>> com.example.app <<<\n\n"
        "java stacktrace:\n"
        "java.lang.IllegalStateException: wrapper\n"
        "\tat com.example.app.Main.onClick(Main.java:10)\n"
        "Caused by: java.lang.NullPointerException: inner\n"
        "\tat com.example.app.Repo.load(Repo.java:20)\n"
        "\n"
        "logcat:\n",
    )
    anr = _report(
        tmp_path,
        "anr.txt",
        "anr",
        "pid: 3200  >>> com.example.app <<<\n\n"
        "--- --- --- --- --- --- --- --- --- --- --- --- --- --- --- ---\n"
        "Cmd line: com.example.app\n\n"
        '"main" prio=5 tid=1 Sleeping\n'
        '  | group="main" sCount=1 dsCount=0\n'
        "  at java.lang.Thread.sleep(Native method)\n"
        "  at com.example.app.Main.onTouch(Main.java:30)\n",
    )
    result = analyze([native, java, anr])
    try:
        fmts = sorted((Path(i.path).name, i.format) for i in result.session.inputs)
        assert fmts == [
            ("anr.txt", "traces"),
            ("java.txt", "java crash"),
            ("native.txt", "tombstone"),
        ]
        found = {f.rule_id: f for f in result.session.findings}
        nat = found["crash.native"]
        assert nat.title == "Native crash com.example.app: SIGSEGV in libapp.so (crash_here)"
        assert nat.first_ts_ns is not None  # from "Crash time"
        jv = found["crash.java"]
        assert jv.title == "Crash com.example.app: NullPointerException"
        assert [(e.start_line, e.end_line) for e in jv.evidence] == [(9, 13)]
        a = found["anr"]
        assert a.title == "ANR in com.example.app: thread dump (no ANR line in the log)"
        assert "Main thread at the ANR (2026-12-10 10:20:30.250): Sleeping" in a.description
        assert "at java.lang.Thread.sleep(Native method)" in a.description
    finally:
        result.close()


def test_bugreport_snapshot_traces_are_not_anrs(tmp_path: Path) -> None:
    text = MAIN.read_text(encoding="utf-8")
    text = text.replace(
        "VM TRACES AT LAST ANR (/data/anr/traces.txt: 2026-12-10 10:00:30)",
        "VM TRACES JUST NOW (/data/anr/dumptrace_x: 2026-12-10 10:05:00)",
    )
    text = text.replace("ANR in com.example.nav", "Something else in com.example.nav").replace(
        "am_anr", "am_xyz"
    )
    f = tmp_path / "bugreport-now.txt"
    f.write_text(text, encoding="utf-8")
    result = analyze([f])
    try:
        assert not [x for x in result.session.findings if x.rule_id.startswith("anr")]
    finally:
        result.close()


def test_init_service_exits(run_log: RunLog) -> None:
    res = run_log(
        """
        12-10 21:27:16.721     0     0 I init    : Service 'exec 3 (/system/bin/recovery-refresh)' (pid 189) exited with status 254 oneshot service took 0.06 seconds in background
        12-10 21:27:17.000     0     0 I init    : Service 'apexd-bootstrap' (pid 150) exited with status 0 oneshot service took 1.2 seconds
        12-10 21:27:18.000     0     0 I init    : Service 'exec 17 (/vendor/bin/modprobe -a -d /vendor/lib/modules btusb.ko)' (pid 485) exited with status 1 waiting took 0.02 seconds
        12-10 21:27:19.000     0     0 I init    : Service 'exec 18 (/vendor/bin/modprobe -a x.ko)' (pid 486) exited with status 1 waiting took 0.02 seconds
        12-10 21:27:20.000     0     0 I init    : Service 'demo_daemon' (pid 600) exited with status 1
        12-10 21:27:21.000     0     0 I init    : Service 'audioserver' (pid 700) killed by signal 6
        """
    )
    found = {(f.rule_id, f.title, f.severity.name, f.count) for f in res.session.findings}
    assert found == {
        (
            "init.command_failed",
            "Init command failed: /system/bin/recovery-refresh (status 254)",
            "LOW",
            1,
        ),
        ("init.command_failed", "Init command failed: /vendor/bin/modprobe (status 1)", "LOW", 2),
        ("init.service_crash", "Native service demo_daemon exited with status 1", "MEDIUM", 1),
        ("init.service_crash", "Native service audioserver killed by signal 6", "HIGH", 1),
    }  # status 0 is a normal end and gives nothing


def test_logcat_all_buffers_kernel_after_main_is_one_boot(run_log: RunLog) -> None:
    # "logcat -b all -d" prints the kernel buffer after main/events, with earlier times
    res = run_log(
        """
        --------- beginning of main
        12-10 21:27:16.405   155   155 I lowmemorykiller: Using psi monitors
        12-10 21:27:16.425   156   156 I linker  : started
        --------- beginning of kernel
        12-10 21:27:11.999     0     0 I         : Linux version 6.1.23-android14
        12-10 21:27:12.999     0     0 I init    : init first stage started!
        12-10 21:27:13.500     0     0 I init    : init second stage started!
        --------- beginning of events
        12-10 21:27:23.681   390   390 I boot_progress_start: 11681
        12-10 21:27:33.522   667   700 I boot_progress_enable_screen: 21522
        """
    )
    assert len(res.session.boots) == 1
    assert res.session.boots[0].started_in_log and res.session.boots[0].enable_screen_ms == 21522
    assert not [f for f in res.session.findings if f.rule_id == "boot.reboot"]


def test_reboot_with_clock_slightly_behind_is_still_a_new_boot(run_log: RunLog) -> None:
    # log captured mid-run; after the reboot the RTC is 90 s behind the first line
    lines = "".join(
        f"12-10 10:0{i // 60}:{i % 60:02d}.000   500   500 I Demo    : running {i}\n"
        for i in range(0, 180, 3)
    )
    res = run_log(
        lines
        + "12-10 09:58:30.000     1     1 I init    : init first stage started!\n12-10 09:58:31.000   500   500 I Demo    : after reboot\n"
    )
    assert len(res.session.boots) == 2
    assert [f.rule_id for f in res.session.findings if f.rule_id == "boot.reboot"] == [
        "boot.reboot"
    ]


def test_service_restart_loop_with_status_zero(run_log: RunLog) -> None:
    loop = "".join(
        f"12-10 10:00:0{i}.000     0     0 I init    : Service 'demo_daemon' (pid {600 + i}) exited with status 0\n"
        for i in range(3)
    )
    res = run_log(
        loop
        + "12-10 10:00:09.000     0     0 I init    : Service 'other_daemon' (pid 700) exited with status 0\n"
    )
    found = [(f.title, f.count) for f in res.session.findings if f.rule_id == "init.service_crash"]
    assert found == [("Native service demo_daemon exited with status 0", 3)]  # once is not a loop


ANDROID14_BUGREPORT = """========================================================
== dumpstate: 2026-12-10 22:09:19
========================================================

Build fingerprint: 'example/demo_car/demo:14/UAA1/1:userdebug/test-keys'
Bugreport format version: 2.0
------ SYSTEM LOG (logcat -v threadtime -v printable -v uid -d *:v) ------
--------- beginning of main
12-10 22:07:10.230  lmkd   158   158 I lowmemorykiller: Using psi monitors
12-10 22:07:10.232  1000   159   159 W linker  : Warning: no linker configuration
--------- beginning of kernel
12-10 22:07:05.999  root     0     0 I         : Linux version 6.1.23-android14
12-10 22:07:06.500  root     0     0 I         : Freeing unused kernel memory
12-10 22:07:06.966  root     0     0 I init    : init first stage started!
12-10 22:07:08.100  root     0     0 I init    : Service 'exec 8 (/system/bin/demo_tool --once)' (pid 247) exited with status 1 waiting took 0.008000 seconds
12-10 22:07:09.000  root     0     0 I init    : init second stage started!
--------- beginning of system
12-10 22:07:20.000  1000   600   600 I ActivityManager: System now ready
------ 0.137s was the duration of 'SYSTEM LOG' ------
------ LOG STATISTICS (logcat -b all -S) ------
size/num main               system          crash           kernel          Total
------ 0.025s was the duration of 'LOG STATISTICS' ------
------ LAST LOGCAT (logcat -L -b all -v threadtime -v printable -v uid -d *:v) ------
--------- beginning of main
12-10 22:01:51.615 shell  4538  5595 I dumpstate: Parsed the node: 4079
--------- beginning of system
12-10 22:01:51.627  1000   691   717 I DropBoxManagerService: add tag=system_server_strictmode
------ 0.004s was the duration of 'LAST LOGCAT' ------
------ KERNEL LOG (logcat -b kernel -v threadtime -v printable -v uid -d *:v) ------
--------- beginning of kernel
12-10 22:07:05.999  root     0     0 I         : Linux version 6.1.23-android14
12-10 22:07:06.500  root     0     0 I         : Freeing unused kernel memory
12-10 22:07:06.966  root     0     0 I init    : init first stage started!
12-10 22:07:08.100  root     0     0 I init    : Service 'exec 8 (/system/bin/demo_tool --once)' (pid 247) exited with status 1 waiting took 0.008000 seconds
12-10 22:07:09.000  root     0     0 I init    : init second stage started!
------ 0.014s was the duration of 'KERNEL LOG' ------
"""


def test_android14_bugreport_kernel_buffer_read_once(tmp_path: Path) -> None:
    # Since Android 14 the kernel buffer is in SYSTEM LOG and again in KERNEL LOG
    # (logcat -b kernel); LAST LOGCAT holds the previous boot.
    f = tmp_path / "bugreport-demo_car-UAA1-2026-12-10-22-09-19.txt"
    f.write_text(ANDROID14_BUGREPORT, encoding="utf-8")
    result = analyze([f])
    findings = result.session.findings
    rules = {x.rule_id: x for x in findings}
    assert "boot.reboot" not in rules  # the previous boot ending is expected, not a reboot
    assert rules["boot.previous"].severity is Severity.INFO
    assert len(result.session.boots) == 2
    failed = [x for x in findings if x.rule_id == "init.command_failed"]
    assert [x.count for x in failed] == [1]  # not doubled by KERNEL LOG
    current = result.session.boots[1]
    assert current.started_in_log and current.first_line == 12  # "Linux version" line
