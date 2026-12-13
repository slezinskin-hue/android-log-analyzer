"""Guided lessons of the Test Lab: small steps, each checked against what was actually done.

A lesson is done when a stored test run proves it (e.g. a run of CtsGestureTestCases exists),
or, for lessons with nothing to check automatically, when the user marks it done. Progress
marked by hand is kept in ``ALA_HOME/testlab/lessons.json``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ala.workspace import data_dir

Summary = dict[str, Any]  # RunStore.list() item


@dataclass(frozen=True, slots=True)
class Lesson:
    id: str
    title: str
    goal: str
    steps: tuple[str, ...]
    look_for: tuple[str, ...]
    preset: dict[str, str] = field(default_factory=dict)  # module / test for the run form
    check: Callable[[list[Summary]], str | None] | None = None  # run id that proves it

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "goal": self.goal,
            "steps": list(self.steps),
            "look_for": list(self.look_for),
            "preset": self.preset,
            "auto": self.check is not None,
        }


def _first(runs: list[Summary], ok: Callable[[Summary], bool]) -> str | None:
    for r in sorted(runs, key=lambda r: r["id"]):
        if ok(r):
            return str(r["id"])
    return None


def _ran(module: str) -> Callable[[list[Summary]], str | None]:
    def check(runs: list[Summary]) -> str | None:
        return _first(
            runs,
            lambda r: (
                f"-m {module}" in r.get("command_line", "")
                and r.get("summary", {}).get("tests", 0) > 0
            ),
        )

    return check


def _one_test(runs: list[Summary]) -> str | None:
    return _first(runs, lambda r: " -t " in f" {r.get('command_line', '')} ")


def _with_failures(runs: list[Summary]) -> str | None:
    return _first(runs, lambda r: r.get("failures", 0) > 0)


def _retried(runs: list[Summary]) -> str | None:
    return _first(runs, lambda r: bool(r.get("retry_of")))


LESSONS: tuple[Lesson, ...] = (
    Lesson(
        id="first-module",
        title="1. Your first CTS module",
        goal="See the whole Trade Federation cycle once, from the command to the result.",
        steps=(
            "Start the ala_aaos emulator (Android Studio → Device Manager).",
            "In 'Run tests on an emulator' choose CtsGestureTestCases and press Run.",
            "Watch the stages: preconditions, installing the test APK, running, reporting.",
            "Open the imported run.",
        ),
        look_for=(
            "The module runs twice: CtsGestureTestCases and CtsGestureTestCases[instant] "
            "(the same tests as an instant app).",
            "The <Build> data of the result: model, build type (userdebug), fingerprint.",
            "Total time: under a minute on the emulator.",
        ),
        preset={"module": "CtsGestureTestCases"},
        check=_ran("CtsGestureTestCases"),
    ),
    Lesson(
        id="one-test",
        title="2. One test only",
        goal="Run a single test, as you would to check a failure after a fix.",
        steps=(
            "Keep CtsGestureTestCases and put android.gesture.cts.GestureTest#testGetStrokes "
            "into 'One test'.",
            "Run it and compare the time with the whole module.",
        ),
        look_for=(
            "The command now has -t <Class>#<method>.",
            "Only that test is in the result; setup and teardown still take most of the time.",
        ),
        preset={
            "module": "CtsGestureTestCases",
            "test": "android.gesture.cts.GestureTest#testGetStrokes",
        },
        check=_one_test,
    ),
    Lesson(
        id="car-api",
        title="3. The car API (CtsCarTestCases)",
        goal="See what Android Automotive adds to Android and how CTS checks it.",
        steps=(
            "Run CtsCarTestCases (about 25 minutes on the emulator: start it and come back).",
            "Open the run; look at the modules table and the failures.",
        ),
        look_for=(
            "'Not applicable' (ASSUMPTION_FAILURE): features the emulator does not have, e.g. "
            "a passenger display. They count as passed.",
            "Failures with 'test timed out': the test waited for something that never came.",
            "Next to each failure: findings from its logcat (crashes, binder errors).",
        ),
        preset={"module": "CtsCarTestCases"},
        check=_ran("CtsCarTestCases"),
    ),
    Lesson(
        id="read-failure",
        title="4. Read a failure",
        goal="Go from a failed test to the reason, like in a bug report.",
        steps=(
            "Open a run with failures and expand one.",
            "Read the first line of the stack trace, then the findings from the logs.",
            "Open the logs in the analyzer and use 'Show in log' on the finding.",
        ),
        look_for=(
            "Assertion (expected/was) = the API answered wrongly; timeout = it never answered; "
            "a crash in the logcat = the app or a service died during the test.",
            "Copy for Jira on the finding gives the log lines for a ticket.",
        ),
        check=_with_failures,
    ),
    Lesson(
        id="retry",
        title="5. Retry and flaky tests",
        goal="Tell a real failure from a flaky one.",
        steps=(
            "In a run with failures press 'Retry failed tests'.",
            "Only the failed tests run again (--include-filter per test).",
            "Look at the retry result: which failures passed this time?",
        ),
        look_for=(
            "Passed on retry = flaky (timing, device state). Failed again = reproducible.",
            "The comparison of the two runs shows flaky tests as 'fixed'.",
        ),
        check=_retried,
    ),
    Lesson(
        id="compare",
        title="6. Compare two runs",
        goal="Find regressions between two builds or two days.",
        steps=(
            "Run the same module twice (or import two results).",
            "In 'Imported runs' choose both and press Compare.",
        ),
        look_for=(
            "New failure = regression; still failing = known problem or device limitation.",
            "ala testlab compare A B --fail-on-new does the same in CI.",
        ),
    ),
    Lesson(
        id="vts-hals",
        title="7. What VTS would test",
        goal="See the HALs of the device: VTS tests each one against its interface.",
        steps=(
            "Open 'HALs of the device' for the emulator (read-only: service list and lshal).",
            "Find the car HALs: android.hardware.automotive.vehicle (VHAL), audiocontrol, evs.",
        ),
        look_for=(
            "AIDL HALs (newer) and HIDL HALs (older, name@version::IInterface).",
            "VTS runs one test module per HAL, e.g. VtsHalAutomotiveVehicle_TargetTest. VTS "
            "has no public prebuilt package: it is built from AOSP, so it does not run here.",
        ),
    ),
)


class LessonProgress:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or data_dir() / "testlab" / "lessons.json"

    def _manual(self) -> dict[str, bool]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {k: bool(v) for k, v in data.get("done", {}).items()}

    def mark(self, lesson_id: str, done: bool) -> None:
        if lesson_id not in {lesson.id for lesson in LESSONS}:
            raise KeyError(f"unknown lesson {lesson_id!r}")
        manual = self._manual()
        manual[lesson_id] = done
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"done": manual}, indent=2), encoding="utf-8")

    def status(self, runs: list[Summary]) -> list[dict[str, Any]]:
        manual = self._manual()
        out = []
        for lesson in LESSONS:
            proof = lesson.check(runs) if lesson.check else None
            out.append(
                lesson.to_dict()
                | {"done": bool(proof) or manual.get(lesson.id, False), "proof_run": proof}
            )
        return out
