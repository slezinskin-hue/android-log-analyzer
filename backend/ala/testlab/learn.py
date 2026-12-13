"""Learning material shown in the Test Lab (what the Google test suites are and how to read them).

Plain data, so the UI renders it without a Markdown library. Facts checked against
source.android.com (December 2026); see docs/CTS_VTS.md for the sources.
"""

from __future__ import annotations

from typing import Any

SUITES: list[dict[str, str]] = [
    {
        "name": "CTS",
        "full": "Compatibility Test Suite",
        "what": "Checks that the public Android API behaves as the Compatibility Definition "
        "Document (CDD) requires: apps, permissions, media, networking, security and the car "
        "API (android.car). About a thousand modules.",
        "where": "Public prebuilt packages from dl.google.com (CTS 14 for x86: about 11 GB).",
    },
    {
        "name": "CTS Verifier",
        "full": "CTS Verifier",
        "what": "Tests that cannot be automated (camera, sensors, audio, Bluetooth with a second "
        "device). An app on the device; a person runs each check and marks the result.",
        "where": "Public prebuilt package next to CTS (about 70 MB).",
    },
    {
        "name": "VTS",
        "full": "Vendor Test Suite",
        "what": "Tests the vendor side: HALs (audio, Vehicle HAL, Bluetooth ...), the kernel "
        "(kselftest, LTP) and the vendor/framework interface (Treble). Mostly C++ GTest "
        "binaries run on the device; needs adb root.",
        "where": "No public prebuilt package: built from AOSP with 'make vts'.",
    },
    {
        "name": "CATBox",
        "full": "Complete Automotive Tests in a Box",
        "what": "Automotive functional and performance tests driven through the UI (settings, "
        "media, dialer, launcher). Not a compatibility suite.",
        "where": "Public prebuilt for Android 14 (arm64 and x86-64, about 670 MB).",
    },
    {
        "name": "GTS",
        "full": "GMS Test Suite",
        "what": "Google services (on cars: Google Automotive Services).",
        "where": "Only for Google partners under agreement.",
    },
]

RUN_STEPS: list[dict[str, str]] = [
    {
        "step": "Preconditions",
        "detail": "Checks and prepares the device: screen, language, network, media files.",
    },
    {
        "step": "Device info",
        "detail": "Installs a helper app that records the build, features "
        "and screen; these become the <Build> attributes of the result.",
    },
    {"step": "Install", "detail": "Installs the module's test APK(s) or pushes test binaries."},
    {
        "step": "Run",
        "detail": "Runs the tests: instrumentation (JUnit on the device), GTest "
        "binaries or host-side tests. Each test reports pass or fail with a stack trace.",
    },
    {
        "step": "Collect",
        "detail": "On failure: logcat (and with options a bugreport and a "
        "screenshot), linked from the failed test in the result.",
    },
    {
        "step": "Clean up and report",
        "detail": "Uninstalls the module and writes "
        "results/<time>.zip with test_result.xml and test_result.html; logs go to logs/<time>/.",
    },
]

STATUSES: list[dict[str, str]] = [
    {"status": "pass", "meaning": "The test passed."},
    {
        "status": "fail",
        "meaning": "The test failed: read the message, the stack trace and the "
        "logcat from the moment of the failure.",
    },
    {"status": "ignored", "meaning": "Skipped on purpose (@Ignore). Counts as passed."},
    {
        "status": "assumption_failure",
        "meaning": "Not applicable to this device (a feature it does not have). Counts as passed.",
    },
    {
        "status": "incomplete",
        "meaning": "Started but did not finish (crash, timeout, device lost). Counts as a failure.",
    },
]

READING: list[str] = [
    "Start with modules that did not finish (done = false): their reason says why the whole "
    "module stopped, often a device problem rather than a test problem.",
    "For a failed test the first line of the stack trace is the assertion; the frames below "
    "it show which API call failed.",
    "Open the logcat of the failure: a crash, ANR or HAL error at the same moment usually "
    "explains it. The Test Lab analyzes these logs and lists the findings next to the test.",
    "Compare with an earlier run of the same build: a new failure is a regression, a test "
    "that fails in both runs is a known problem or a device limitation.",
    "Results from an emulator or a userdebug build are not certification results; some "
    "tests expect a 'user' build and real hardware.",
]

EXERCISES: list[dict[str, str]] = [
    {
        "title": "Read a result",
        "detail": "Import any results zip (or test_result.xml) and find the module, the test "
        "case, the failure message and the device build in the result.",
    },
    {
        "title": "Failure with context",
        "detail": "Import a result together with its logs folder and open the findings linked "
        "to a failed test: what happened on the device at that moment?",
    },
    {
        "title": "Regression check",
        "detail": "Import two runs of the same module and compare them: new failures, fixed "
        "tests, tests that fail in both.",
    },
    {
        "title": "Run your first module",
        "detail": "In 'Run tests on an emulator' pick CtsGestureTestCases (under a minute on the "
        "ala_aaos emulator) and watch the stages: the module runs twice, once as a normal app "
        "and once as an instant app ([instant]). Then open the imported run.",
    },
    {
        "title": "The car API",
        "detail": "Run CtsCarTestCases: tests of android.car (properties, power, audio, user "
        "management). Failures on the emulator often come from hardware the emulator does not "
        "have: read the message and the logcat before calling it a bug.",
    },
    {
        "title": "One test only",
        "detail": "Copy a failed test's Class#method into 'One test' and run it again: Tradefed "
        "runs just that test, which is how a failure is checked after a fix.",
    },
]

COMMANDS: list[dict[str, str]] = [
    {"command": "./android-cts/tools/cts-tradefed", "meaning": "Start the CTS console."},
    {"command": "list modules", "meaning": "Names of all modules in the package."},
    {"command": "run cts -m CtsGestureTestCases", "meaning": "Run one module."},
    {"command": "run cts -m <module> -t <Class>#<method>", "meaning": "Run one test."},
    {"command": "run cts -m <module> -s emulator-5554", "meaning": "Choose the device."},
    {
        "command": "run cts -m <module> --logcat-on-failure --bugreport-on-failure",
        "meaning": "Collect more logs for failures.",
    },
    {"command": "list results", "meaning": "Earlier sessions and how many modules completed."},
    {"command": "run retry --retry <session>", "meaning": "Run again what failed or did not run."},
]


def learn_content() -> dict[str, Any]:
    return {
        "suites": SUITES,
        "run_steps": RUN_STEPS,
        "statuses": STATUSES,
        "reading": READING,
        "exercises": EXERCISES,
        "commands": COMMANDS,
        "host": "Trade Federation officially runs on 64-bit Linux (glibc 2.17+) with JDK 11 "
        "for Android 11 and later. On Windows use WSL2 with Ubuntu.",
    }
