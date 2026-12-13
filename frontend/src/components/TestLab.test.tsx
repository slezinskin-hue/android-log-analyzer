import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { TestCompareData, TestRunDetail } from "../api";
import { parseHash } from "../route";
import { mockFetch } from "../test-utils";
import { TestCompareView, TestRunView } from "./TestLab";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const SUMMARY = { pass: 4, failed: 1, modules_done: 1, modules_total: 2, ignored: 1, assumption_failure: 1, incomplete: 0 };

const RUN: TestRunDetail = {
  id: "r1",
  imported_at: "2026-12-13T12:00:00",
  source: ["results.zip"],
  session_id: "s1",
  suite: { name: "CTS", version: "14_r14", plan: "cts" },
  plan: "cts",
  command_line: "cts -m CtsGestureTestCases",
  start: "Sun Dec 13 10:00:00 CET 2026",
  devices: "emulator-5554",
  device: "Car on x86_64 emulator",
  fingerprint: "Android/sdk_gcar_x86_64/emulator_car64_x86_64:14/UAA1/1:userdebug/test-keys",
  summary: SUMMARY,
  modules: 2,
  failures: 1,
  logs_state: "ready",
  run: {
    suite: { name: "CTS", version: "14_r14", plan: "cts" },
    attributes: { command_line_args: "cts -m CtsGestureTestCases", start_display: "a", end_display: "b" },
    build: { build_model: "Car on x86_64 emulator", build_type: "userdebug", build_version_release: "14" },
    summary: SUMMARY,
    modules: [
      { name: "CtsGestureTestCases", abi: "x86_64", runtime_ms: 25000, done: true, passed: 2, total: 3, failed: 1, reason: null },
      { name: "CtsQuietTestCases", abi: "x86_64", runtime_ms: 1000, done: true, passed: 3, total: 3, failed: 0, reason: null },
      {
        name: "CtsCarTestCases", abi: "x86_64", runtime_ms: 412000, done: false, passed: 2, total: 4, failed: 0,
        reason: { message: "Instrumentation run failed due to 'Process crashed.'" },
      },
    ],
    failures: [
      {
        key: "k1", module: "CtsGestureTestCases", abi: "x86_64", test_case: "android.gesture.cts.GestureTest",
        test: "testGetStrokes", status: "fail", message: "java.lang.AssertionError: expected:<2> but was:<1>",
        stack: "java.lang.AssertionError\n\tat GestureTest.java:88", error_name: "TEST_FAILURE",
        logs: [{ kind: "logcat", name: "x", url: "/x.txt", stored: "0001-logcat.txt" }],
        findings: [{ id: "f1", rule_id: "crash.java", severity: "high", title: "Crash android.gesture.cts: IllegalStateException" }],
      },
    ],
  },
};

describe("TestRunView", () => {
  it("shows modules with problems, failures and the findings from their logs", async () => {
    mockFetch({ "/api/testlab/runs/r1": RUN });
    render(<TestRunView id="r1" />);
    expect(await screen.findByText("CTS 14_r14")).toBeTruthy();
    expect(screen.getByText("CtsCarTestCases")).toBeTruthy();
    expect(screen.queryByText("CtsQuietTestCases")).toBeNull(); // only modules with problems by default
    expect(screen.getByText(/not a certification result/)).toBeTruthy();
    expect(screen.getByText("testGetStrokes")).toBeTruthy();
    expect(screen.getByText("Crash android.gesture.cts: IllegalStateException")).toBeTruthy();
    fireEvent.click(screen.getByLabelText(/only with failures/));
    expect(screen.getByText("CtsQuietTestCases")).toBeTruthy();
  });
});

describe("TestCompareView", () => {
  it("lists changed tests and filters by change", async () => {
    const data: TestCompareData = {
      summary: { new_failure: 1, fixed: 1, still_failing: 0, new_test: 1, removed: 0 },
      rows: [
        { change: "new_failure", module: "CtsCarTestCases", abi: "x86_64", test: "A#b", base_status: "pass", new_status: "fail", message: "boom" },
        { change: "fixed", module: "CtsGestureTestCases", abi: "x86_64", test: "C#d", base_status: "fail", new_status: "pass", message: "" },
        { change: "new_test", module: "CtsCarTestCases", abi: "x86_64", test: "E#f", base_status: null, new_status: "pass", message: "" },
      ],
      base: { id: "a", summary: SUMMARY, suite: { name: "CTS" }, build: {} },
      new: { id: "b", summary: SUMMARY, suite: { name: "CTS" }, build: {} },
    };
    mockFetch({ "/api/testlab/compare": data });
    render(<TestCompareView base="a" newer="b" />);
    expect(await screen.findByText("A#b")).toBeTruthy();
    expect(screen.getByText("C#d")).toBeTruthy();
    expect(screen.queryByText("E#f")).toBeNull(); // new tests hidden by default
    fireEvent.click(screen.getByRole("button", { name: /new test: 1/ }));
    expect(screen.getByText("E#f")).toBeTruthy();
  });
});

describe("routes", () => {
  it("parses Test Lab routes", () => {
    expect(parseHash("#/testlab")).toEqual({ page: "testlab" });
    expect(parseHash("#/testlab/run/r%201")).toEqual({ page: "testrun", id: "r 1" });
    expect(parseHash("#/testlab/compare/a/b")).toEqual({ page: "testcompare", base: "a", new: "b" });
  });
});
