"""Domain modules: built-in rules on an AAOS log, SELinux denials and the ``rules`` CLI."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from ala.analyzers.selinux import selinux_type
from ala.cli import app
from ala.engine import analyze
from ala.model import Severity
from tests.conftest import FIXTURES, RunLog

AAOS = FIXTURES / "logcat" / "threadtime_aaos.txt"
runner = CliRunner()


@pytest.fixture(scope="module")
def aaos() -> dict[str, list[str]]:
    result = analyze([AAOS], year=2026)
    try:
        s = result.session
        return {
            "rules": sorted({f.rule_id for f in s.findings}),
            "titles": [f.title for f in s.findings],
            "lanes": sorted({e.lane for e in s.timeline}),
            "events": [f"{e.kind}: {e.label}" for e in s.timeline],
        }
    finally:
        result.close()


def test_aaos_log_triggers_the_domain_rules(aaos: dict[str, list[str]]) -> None:
    assert set(aaos["rules"]) >= {
        "bt.stack_restart",
        "bt.bond_failed",
        "bt.profile_connect_failed",
        "bt.profile_disconnects",
        "audio.server_died",
        "audio.write_blocked",
        "audio.underrun",
        "audio.hal_error",
        "car.vhal.error",
        "car.service_restart",
        "car.user_switch_failed",
        "car.evs_error",
        "car.power.shutdown_stuck",
        "car.power.no_resume",
        "thermal.throttling",
        "wifi.disconnects",
        "wifi.network_disabled",
        "binder.transaction_failed",
        "package.install_failed",
        "selinux.denial",
        "selinux.policy_proposal",
    }
    assert "Package installation failed (INSTALL_FAILED_UPDATE_INCOMPATIBLE)" in aaos["titles"]


def test_aaos_timeline_lanes(aaos: dict[str, list[str]]) -> None:
    assert set(aaos["lanes"]) >= {"bluetooth", "audio", "car", "power", "thermal", "network"}
    assert "bt.adapter_state: Bluetooth adapter: ON" in aaos["events"]
    assert "car.power.state: Car power state: SUSPEND_ENTER" in aaos["events"]
    assert "power.sleep: Going to sleep (power_button)" in aaos["events"]


# -- SELinux ----------------------------------------------------------------------------------


def test_selinux_type() -> None:
    assert selinux_type("u:r:untrusted_app:s0:c512,c768") == "untrusted_app"
    assert selinux_type("weird") == "weird"


def test_selinux_groups_dedups_and_proposes_policy(run_log: RunLog) -> None:
    res = run_log(
        """
        12-10 10:00:00.000  2200  2200 W app     : type=1400 audit(0.0:7): avc: denied { read } for name="x" scontext=u:r:untrusted_app:s0:c1 tcontext=u:object_r:vendor_file:s0 tclass=file permissive=0
        12-10 10:00:00.001   500   500 I auditd  : type=1400 audit(0.0:7): avc: denied { read } for comm="app" name="x" scontext=u:r:untrusted_app:s0:c1 tcontext=u:object_r:vendor_file:s0 tclass=file permissive=0
        12-10 10:00:01.000   500   500 I auditd  : type=1400 audit(0.0:8): avc: denied { open } for comm="app" path="/vendor/x" scontext=u:r:untrusted_app:s0:c1 tcontext=u:object_r:vendor_file:s0 tclass=file permissive=0
        12-10 10:00:02.000   400   400 E SELinux : avc:  denied  { find } for interface=vendor.demo.IRadio sid=u:r:radio_app:s0 pid=4000 scontext=u:r:radio_app:s0 tcontext=u:object_r:demo_hwservice:s0 tclass=hwservice_manager permissive=1
        12-10 10:00:03.000   400   400 I Other   : avc: granted { read } is not a denial
        """
    )
    by_rule: dict[str, list] = {}
    for f in res.session.findings:
        by_rule.setdefault(f.rule_id, []).append(f)
    denials = {f.signature: f for f in by_rule["selinux.denial"]}
    app_file = denials["untrusted_app|vendor_file|file"]
    assert app_file.count == 2  # serial 7 twice + serial 8
    assert app_file.title == "SELinux denied {open read} for untrusted_app on vendor_file:file"
    assert app_file.severity is Severity.MEDIUM
    assert "allow untrusted_app vendor_file:file { open read };" in (app_file.hint or "")
    assert "comm: app" in app_file.description and "path: /vendor/x" in app_file.description
    hw = denials["radio_app|demo_hwservice|hwservice_manager"]
    assert hw.severity is Severity.LOW
    assert "permissive" in hw.description
    (proposal,) = by_rule["selinux.policy_proposal"]
    assert proposal.severity is Severity.INFO
    assert proposal.hint is not None
    assert proposal.hint.splitlines()[1:] == [
        "allow radio_app demo_hwservice:hwservice_manager find;",
        "allow untrusted_app vendor_file:file { open read };",
    ]


# -- CLI --------------------------------------------------------------------------------------


def _rules_file(tmp_path: Path, rules: list[dict[str, object]]) -> Path:
    path = tmp_path / "my_rules.yaml"
    path.write_text(yaml.safe_dump(rules), encoding="utf-8")
    return path


MY_RULE = {
    "id": "my.radio.tuner_timeout",
    "category": "other",
    "severity": "high",
    "title": "Tuner timeout on {band}",
    "group_by": ["band"],
    "match": {"tag": "TunerHal", "message": r"timeout band=(?P<band>\w+)"},
}


def test_rules_list(tmp_path: Path) -> None:
    res = runner.invoke(app, ["rules", "list"], env={"COLUMNS": "200"})
    assert res.exit_code == 0, res.output
    assert "car.power.no_resume" in res.output and "builtin" in res.output
    custom = _rules_file(tmp_path, [MY_RULE])
    res = runner.invoke(app, ["rules", "list", "--rules", str(custom)], env={"COLUMNS": "200"})
    assert res.exit_code == 0, res.output
    assert "my.radio.tuner_timeout" in res.output


def test_rules_test_reports_per_rule(tmp_path: Path) -> None:
    custom = _rules_file(
        tmp_path,
        [
            MY_RULE,
            {**MY_RULE, "id": "my.silent", "match": {"tag": "Nope", "message": r"(?P<band>x)"}},
        ],
    )
    log = tmp_path / "log.txt"
    log.write_text(
        "12-10 10:00:00.000   100   100 E TunerHal: timeout band=FM\n"
        "12-10 10:00:01.000   100   100 E TunerHal: timeout band=FM\n"
        "12-10 10:00:02.000   100   100 E TunerHal: timeout band=AM\n",
        encoding="utf-8",
    )
    res = runner.invoke(app, ["rules", "test", str(custom), str(log)], env={"COLUMNS": "200"})
    assert res.exit_code == 1  # my.silent found nothing
    assert "2 rule(s) are valid" in res.output
    assert "Tuner timeout on FM" in res.output and "Tuner timeout on AM" in res.output
    assert "No result from: my.silent" in res.output
    only = _rules_file(tmp_path, [MY_RULE])
    assert runner.invoke(app, ["rules", "test", str(only), str(log)]).exit_code == 0


def test_rules_test_invalid_file(tmp_path: Path) -> None:
    bad = _rules_file(tmp_path, [{**MY_RULE, "match": {"tag": "X", "message": "(bad"}}])
    log = tmp_path / "log.txt"
    log.write_text("12-10 10:00:00.000   100   100 E X: y\n", encoding="utf-8")
    res = runner.invoke(app, ["rules", "test", str(bad), str(log)])
    assert res.exit_code == 2
    assert "not a valid regular expression" in res.output


def test_analyze_with_private_rules(tmp_path: Path) -> None:
    custom = _rules_file(tmp_path, [MY_RULE])
    log = tmp_path / "log.txt"
    log.write_text(
        "12-10 10:00:00.000   100   100 E TunerHal: timeout band=DAB\n", encoding="utf-8"
    )
    res = runner.invoke(
        app, ["analyze", str(log), "--year", "2026", "--rules", str(custom)], env={"COLUMNS": "200"}
    )
    assert res.exit_code == 0, res.output
    assert "Tuner timeout on DAB" in res.output
    bad = tmp_path / "bad.yaml"
    bad.write_text("- {id: x}\n", encoding="utf-8")
    res = runner.invoke(app, ["analyze", str(log), "--rules", str(bad)])
    assert res.exit_code == 2
    assert "missing 'category'" in res.output


def test_android14_bluetooth_and_power_lines(run_log: RunLog) -> None:
    res = run_log(
        """
        12-10 21:27:30.401   958  1011 I CarPowerManagementService: setCurrentState CpmsState canPostpone=false, carPowerStateListenerState=1, mShutdownType=1, CpmsState=WAIT_FOR_VHAL(0)
        12-10 21:27:30.410   958  1011 I CarPowerManagementService: setCurrentState CpmsState canPostpone=false, carPowerStateListenerState=6, mShutdownType=1, CpmsState=ON(1)
        12-10 21:27:35.564   667   769 D BluetoothManagerService: broadcastIntentStateChange: action=BLE_STATE_CHANGED prevState=OFF newState=BLE_TURNING_ON
        12-10 21:27:35.667   667   769 D BluetoothManagerService: broadcastIntentStateChange: action=STATE_CHANGED prevState=OFF newState=TURNING_ON
        12-10 21:27:35.900   667   769 D BluetoothManagerService: broadcastIntentStateChange: action=STATE_CHANGED prevState=TURNING_ON newState=ON
        12-10 21:27:25.063   465   465 E AudioFlinger: loadHwModule() error -22 loading module a2dp
        12-10 21:27:25.064   465   465 E AudioFlinger: loadHwModule() error -22 loading module primary
        """
    )
    labels = [e.label for e in res.session.timeline]
    assert labels.count("Car power state: WAIT_FOR_VHAL") == 1 and "Car power state: ON" in labels
    assert [lbl for lbl in labels if lbl.startswith("Bluetooth adapter")] == [
        "Bluetooth adapter: TURNING_ON",
        "Bluetooth adapter: ON",
    ]  # BLE_STATE_CHANGED duplicates are skipped
    audio = [f for f in res.session.findings if f.rule_id == "audio.hal_error"]
    assert [f.count for f in audio] == [1]  # only 'primary'; a2dp/usb modules may be missing


def test_unknown_process_title(run_log: RunLog) -> None:
    res = run_log(
        "12-10 21:27:32.085   667   667 W Looper  : Slow delivery took 5369ms main h=x c=null m=0\n"
    )
    assert [f.title for f in res.session.findings] == [
        "Slow message handling on thread main in unknown process"
    ]
