"""Faults injected on the Android Automotive 14 emulator, each found exactly once.

``fixtures/emulator/aaos14_faults.txt`` is an excerpt of ``ala collect`` output from the
``sdk_gcar_x86_64`` emulator (AOSP, no personal data) after these injections (root shell):

* ``am crash <pid of com.android.car.media>`` - Java crash;
* ``kill -SEGV <pid of media.extractor>`` - native crash of a daemon;
* ``kill -STOP`` of the launcher plus key events - input-dispatch ANR;
* ``kill -ABRT <pid of media.metrics>`` three times - native crash loop;
* ``kill -SEGV <pid of system_server>`` - Android restart without a kernel reboot.
"""

from pathlib import Path

from ala.engine import analyze
from ala.model import Severity

FIXTURE = Path(__file__).parent / "fixtures" / "emulator" / "aaos14_faults.txt"


def test_each_injected_fault_is_found_once() -> None:
    result = analyze([FIXTURE])
    try:
        found = {
            (f.rule_id, f.process, f.severity, f.count)
            for f in result.session.findings
            if f.severity >= Severity.HIGH
        }
        assert found == {
            ("crash.java", "com.android.car.media", Severity.HIGH, 1),
            ("crash.native", "media.extractor", Severity.HIGH, 1),
            ("anr", "com.android.car.carlauncher", Severity.HIGH, 1),
            ("crash.native", "media.metrics", Severity.HIGH, 3),
            ("crash.native", "system_server", Severity.CRITICAL, 1),
            ("boot.soft_restart", None, Severity.HIGH, 1),
        }
        rules = {f.rule_id: f for f in result.session.findings}
        assert "boot.reboot" not in rules  # the kernel kept running
        soft = rules["boot.soft_restart"]
        assert "Before boot #1: Native crash system_server" in soft.description
        assert [b.soft_restart for b in result.session.boots] == [False, True]
    finally:
        result.close()


ANR_FILE = """Subject: Input dispatching timed out (4510d07 com.example.launcher/com.example.launcher.Main (server) is not responding. Waited 5003ms for KeyEvent).
RssHwmKb: 192620

----- pid 655 at 2026-12-10 22:16:01.845982778+0100 -----
Cmd line: system_server

"main" prio=5 tid=1 Native
  at android.os.MessageQueue.nativePollOnce(Native method)

----- end 655 -----

----- pid 465 at 2026-12-10 22:16:02.215613715+0100 -----
Cmd line: /system/bin/surfaceflinger

----- end 465 -----
"""


def test_anr_file_context_dumps_are_not_anrs(tmp_path: Path) -> None:
    # The frozen app could not dump itself; the other processes are only context.
    f = tmp_path / "anr_2026-12-10-22-15-49-827"
    f.write_text(ANR_FILE, encoding="utf-8")
    result = analyze([f])
    try:
        assert not [x for x in result.session.findings if x.rule_id.startswith("anr")]
    finally:
        result.close()

    app = ANR_FILE.replace(
        "----- pid 465",
        '----- pid 1587 at 2026-12-10 22:16:02.3+0100 -----\nCmd line: com.example.launcher\n\n"main" prio=5 tid=1 Runnable\n  at com.example.launcher.Main.onKey(Main.java:42)\n\n----- end 1587 -----\n\n----- pid 465',
    )
    f.write_text(app, encoding="utf-8")
    result = analyze([f])
    try:
        anrs = [x for x in result.session.findings if x.rule_id.startswith("anr")]
        assert [x.process for x in anrs] == ["com.example.launcher"]
    finally:
        result.close()
