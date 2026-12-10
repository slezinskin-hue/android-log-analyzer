"""Analyzer behaviour on small inline logs (run through the full engine)."""

from ala.model import Category, Severity
from tests.conftest import RunLog


def by_rule(result, rule_id: str):  # type: ignore[no-untyped-def]
    return [f for f in result.session.findings if f.rule_id == rule_id]


def test_java_crash_grouping_hint_and_system_severity(run_log: RunLog) -> None:
    r = run_log(
        """
        12-10 08:00:00.000   800   820 I ActivityManager: Start proc 1488:com.example.media/u0a62 for service
        12-10 08:00:21.731  1488  1488 E AndroidRuntime: FATAL EXCEPTION: main
        12-10 08:00:21.731  1488  1488 E AndroidRuntime: Process: com.example.media, PID: 1488
        12-10 08:00:21.731  1488  1488 E AndroidRuntime: java.lang.RuntimeException: Unable to start service
        12-10 08:00:21.731  1488  1488 E AndroidRuntime:     at android.app.ActivityThread.handleServiceArgs(ActivityThread.java:4950)
        12-10 08:00:21.731  1488  1488 E AndroidRuntime: Caused by: java.lang.NullPointerException: x is null
        12-10 08:00:21.731  1488  1488 E AndroidRuntime:     at com.example.media.Player.start(Player.java:88)
        12-10 08:00:21.731  1488  1488 E AndroidRuntime:     at com.example.media.Player.lambda$run$3(Player.java:12)
        12-10 08:00:21.731  1488  1488 E AndroidRuntime:     ... 5 more
        12-10 08:00:30.000   800   800 E AndroidRuntime: FATAL EXCEPTION IN SYSTEM PROCESS: android.bg
        12-10 08:00:30.000   800   800 E AndroidRuntime: java.lang.IllegalStateException: bad
        12-10 08:00:30.000   800   800 E AndroidRuntime:     at com.android.server.Foo.bar(Foo.java:1)
        """
    )
    app, system = sorted(by_rule(r, "crash.java"), key=lambda f: f.severity)
    assert app.title == "Crash com.example.media: NullPointerException"
    assert app.severity is Severity.HIGH
    assert app.signature.endswith(
        "RuntimeException|java.lang.NullPointerException|"
        "com.example.media.Player.start;com.example.media.Player.$N"
    )
    assert "null object was dereferenced" in (app.hint or "")
    assert [(e.start_line, e.end_line) for e in app.evidence] == [(2, 9)]
    assert system.severity is Severity.CRITICAL


def test_same_crash_twice_is_one_finding(run_log: RunLog) -> None:
    crash = """
        12-10 08:00:{s}.000  {pid}  {pid} E AndroidRuntime: FATAL EXCEPTION: main
        12-10 08:00:{s}.000  {pid}  {pid} E AndroidRuntime: Process: com.x, PID: {pid}
        12-10 08:00:{s}.000  {pid}  {pid} E AndroidRuntime: java.lang.IllegalStateException: boom {pid}
        12-10 08:00:{s}.000  {pid}  {pid} E AndroidRuntime:     at com.x.A.b(A.java:1)
        """
    text = crash.format(s="10", pid=100) + crash.format(s="20", pid=200).lstrip("\n")
    [f] = by_rule(run_log(text), "crash.java")
    assert f.count == 2 and len(f.evidence) == 2


def test_native_crash_with_and_without_tombstone(run_log: RunLog) -> None:
    r = run_log(
        """
        12-10 09:15:02.345  2210  2235 F libc    : Fatal signal 11 (SIGSEGV), code 1 (SEGV_MAPERR), fault addr 0x8 in tid 2235 (W), pid 2210 (vendor.foo)
        12-10 09:15:02.512  2260  2260 F DEBUG   : *** *** *** *** *** *** *** ***
        12-10 09:15:02.513  2260  2260 F DEBUG   : pid: 2210, tid: 2235, name: W  >>> vendor.foo <<<
        12-10 09:15:02.513  2260  2260 F DEBUG   : signal 11 (SIGSEGV), code 1 (SEGV_MAPERR), fault addr 0x8
        12-10 09:15:02.520  2260  2260 F DEBUG   :       #00 pc 0000000000001234  /apex/lib64/bionic/libc.so (memcpy+20)
        12-10 09:15:02.520  2260  2260 F DEBUG   :       #01 pc 0000000000005678  /vendor/lib64/libfoo.so (Foo::run()+8)
        12-10 09:15:05.000  3100  3100 F libc    : Fatal signal 6 (SIGABRT), code -1 (SI_QUEUE) in tid 3100 (main), pid 3100 (com.app)
        12-10 09:15:05.100  3150  3150 F DEBUG   : *** *** *** *** *** *** *** ***
        12-10 09:15:05.100  3150  3150 F DEBUG   : pid: 3100, tid: 3100, name: main  >>> com.app <<<
        12-10 09:15:05.100  3150  3150 F DEBUG   : signal 6 (SIGABRT), code -1 (SI_QUEUE), fault addr --------
        12-10 09:15:05.100  3150  3150 F DEBUG   : Abort message: 'Check failed: size 12 > 4'
        """
    )
    vendor, app = sorted(by_rule(r, "crash.native"), key=lambda f: -f.severity)
    assert vendor.severity is Severity.CRITICAL
    assert vendor.title == "Native crash vendor.foo: SIGSEGV in libfoo.so (Foo::run())"
    assert "Null pointer" in (vendor.hint or "")
    assert app.severity is Severity.HIGH
    assert app.signature == "com.app|SIGABRT|Check failed: size N > N"
    assert "Abort message: Check failed" in app.description


def test_init_named_child_is_not_critical(run_log: RunLog) -> None:
    r = run_log(
        """
        12-10 09:15:05.000  1191  1191 F libc    : Fatal signal 6 (SIGABRT), code -1 (SI_QUEUE) in tid 1191 (init), pid 1191 (init)
        12-10 09:16:05.000     1     1 F libc    : Fatal signal 6 (SIGABRT), code -1 (SI_QUEUE) in tid 1 (init), pid 1 (init)
        """
    )
    [f] = by_rule(r, "crash.native")  # same signature: merged, the worst severity wins
    assert f.count == 2 and f.severity is Severity.CRITICAL
    r2 = run_log(
        "12-10 09:15:05.000  1191  1191 F libc    : Fatal signal 6 (SIGABRT), code -1 "
        "(SI_QUEUE) in tid 1191 (init), pid 1191 (init)\n",
        name="child.txt",
    )
    assert by_rule(r2, "crash.native")[0].severity is Severity.HIGH


def test_anr_event_and_activity_manager_merge(run_log: RunLog) -> None:
    r = run_log(
        """
        12-10 08:00:44.900   815   833 I am_anr  : [0,1420,com.example.launcher,952745540,Input dispatching timed out (x)]
        12-10 08:00:45.000   815   833 E ActivityManager: ANR in com.example.launcher (com.example.launcher/.Home)
        12-10 08:00:45.000   815   833 E ActivityManager: PID: 1420
        12-10 08:00:45.000   815   833 E ActivityManager: Reason: Input dispatching timed out (Waiting 500.0ms)
        12-10 08:09:00.000   815   833 E ActivityManager: ANR in com.example.radio
        12-10 08:09:00.000   815   833 E ActivityManager: Reason: Broadcast of Intent { act=android.intent.action.BOOT_COMPLETED flg=0x9000010 }
        """
    )
    anrs = {f.process: f for f in by_rule(r, "anr")}
    launcher = anrs["com.example.launcher"]
    assert launcher.signature == "com.example.launcher|Input dispatching timed out"
    assert launcher.count == 1  # am_anr event + ActivityManager block = one ANR
    assert [(e.start_line, e.end_line) for e in launcher.evidence] == [(1, 4)]
    assert "Component: com.example.launcher/.Home" in launcher.description
    assert anrs["com.example.radio"].title.endswith(
        "Broadcast android.intent.action.BOOT_COMPLETED"
    )


def test_lmk_bands(run_log: RunLog) -> None:
    r = run_log(
        """
        12-10 08:00:01.000   355   355 I lowmemorykiller: Kill 'com.a' (101), uid 10070, oom_score_adj 900 to free 1000kB rss
        12-10 08:00:02.000   355   355 I lowmemorykiller: Kill 'com.b' (102), uid 10071, oom_score_adj 950 to free 1000kB rss
        12-10 08:00:03.000   355   355 I lowmemorykiller: Kill 'com.nav' (103), uid 10072, oom_score_adj 200 to free 9000kB rss, 0kB swap; reason: low watermark is breached
        12-10 08:00:04.000   355   355 I lmkd    : Kill 'com.nav' (104), uid 10072, oom_score_adj 200 to free 9000kB rss
        12-10 08:00:05.000   355   355 I lmkd    : Kill 'persist.svc' (105), uid 1000, oom_score_adj -800 to free 1kB rss
        """
    )
    found = {f.signature: f for f in by_rule(r, "memory.lmk")}
    assert found["*|cached"].severity is Severity.LOW and found["*|cached"].count == 2
    assert (
        found["com.nav|visible"].severity is Severity.HIGH and found["com.nav|visible"].count == 2
    )
    assert "low watermark" in found["com.nav|visible"].description
    assert found["persist.svc|system"].severity is Severity.CRITICAL


def test_restart_loop_ignores_cached_and_lmk_deaths(run_log: RunLog) -> None:
    lines = []
    for i, pid in enumerate([10, 11, 12]):
        lines.append(
            f"12-10 08:00:0{i * 3}.000   800   900 I ActivityManager: "
            f"Process com.loop (pid {pid}) has died: fg  SVC"
        )
        lines.append(
            f"12-10 08:00:0{i * 3}.000   800   900 I ActivityManager: "
            f"Process com.cache (pid {pid + 100}) has died: cch+ 5 CEM"
        )
    lines += [
        "12-10 08:00:30.000   355   355 I lowmemorykiller: Kill 'com.lmk' (50), uid 1, adj 900",
        "12-10 08:00:30.100   800   900 I ActivityManager: Process com.lmk (pid 50) has died: prev",
    ] * 3
    r = run_log("\n".join(lines))
    [loop] = by_rule(r, "process.restart_loop")
    assert loop.process == "com.loop" and loop.count == 3
    assert "died 3 times within 6.0 s" in loop.description


def test_restart_loop_needs_deaths_close_in_time(run_log: RunLog) -> None:
    r = run_log(
        "\n".join(
            f"12-10 {h:02d}:00:00.000   800   900 I ActivityManager: "
            f"Process com.slow (pid {h}) has died: fg  SVC"
            for h in (8, 9, 10)
        )
    )
    assert not by_rule(r, "process.restart_loop")


def test_watchdog_and_framework_restart(run_log: RunLog) -> None:
    r = run_log(
        """
        12-10 10:02:00.000   800   815 W Watchdog: *** WATCHDOG KILLING SYSTEM PROCESS: Blocked in handler on main thread (main)
        12-10 10:02:00.400   500   500 E Zygote  : System server process 800 has died. Restarting Zygote!
        """
    )
    rules = sorted(f.rule_id for f in r.session.findings if f.category is Category.SYSTEM)
    assert rules == ["system.framework_restart", "system.watchdog"]
    assert all(f.severity is Severity.CRITICAL for f in r.session.findings)


def test_incomplete_boot(run_log: RunLog) -> None:
    r = run_log(
        """
        12-10 10:00:00.000     1     1 I init    : init first stage started!
        12-10 10:00:04.000   600   600 I boot_progress_start: 4000
        12-10 10:05:00.000   700   700 E Foo     : still waiting
        """
    )
    [f] = by_rule(r, "boot.incomplete")
    assert f.severity is Severity.MEDIUM


def test_chatty_and_dropped_lines(run_log: RunLog) -> None:
    r = run_log(
        """
        12-10 08:00:55.000   815   830 I chatty  : uid=1000(system) ActivityManager identical 14 lines
        12-10 08:00:56.000   815   830 I chatty  : uid=1000(system) Binder expire 120 lines
        12-10 08:00:57.000   815   830 I chatty  : uid=1000(system) Binder expire 30 lines
        """
    )
    [dropped] = by_rule(r, "logging.dropped")
    assert dropped.title == "Log loss: logd dropped 150 lines"
    assert by_rule(r, "logging.chatty")[0].severity is Severity.INFO


def test_log_storm(run_log: RunLog) -> None:
    lines = [f"12-10 08:0{m}:00.000   1   1 I Quiet: tick" for m in range(6)]
    lines += [
        f"12-10 08:06:{i // 100 % 60:02d}.{i % 1000:03d}   9   9 E Noisy: spam" for i in range(3500)
    ]
    r = run_log("\n".join(lines))
    [storm] = by_rule(r, "logging.storm")
    assert "Noisy (3500)" in storm.description


def test_no_findings_on_clean_log(run_log: RunLog) -> None:
    r = run_log("12-10 08:00:00.000   1   1 I Hello: world\n")
    assert r.session.findings == []
