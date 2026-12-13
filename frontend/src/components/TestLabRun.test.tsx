import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { HostStatus, LabJob } from "../api";
import { parseHash } from "../route";
import { mockFetch } from "../test-utils";
import { RunTests, TestJobView } from "./TestLabRun";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const HOST: HostStatus = {
  ok: true,
  platform: "wsl",
  distro: "Ubuntu",
  problems: [],
  java: "openjdk 11",
  adb: "37.0.3",
  devices: ["emulator-5554", "R58M12ABC"],
  targets: ["emulator-5554"],
  catalog: [
    { id: "cts-14", name: "CTS", version: "14_r14", android: "14", url: "u", size_mb: 10918, description: "CTS", installed: true },
    { id: "catbox-14", name: "CATBox", version: "14", android: "14", url: "u", size_mb: 670, description: "CATBox", installed: false },
  ],
};

describe("RunTests", () => {
  it("offers emulators only and previews the command", async () => {
    mockFetch({
      "/api/testlab/host": HOST,
      "/api/testlab/jobs": [],
      "/api/testlab/command": { command: "./android-cts/tools/cts-tradefed run commandAndExit cts -m CtsGestureTestCases -s emulator-5554 --logcat-on-failure", allowed: true },
    });
    render(<RunTests />);
    expect(await screen.findByText("ready")).toBeTruthy();
    expect(screen.getByText(/Other devices are not offered: R58M12ABC/)).toBeTruthy();
    expect(screen.getByRole("button", { name: /Download 0.7 GB/ })).toBeTruthy();
    expect(await screen.findByText(/cts-tradefed run commandAndExit cts -m CtsGestureTestCases/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Run on emulator-5554" })).toBeTruthy();
  });

  it("explains what is missing on the host", async () => {
    mockFetch({
      "/api/testlab/host": { ...HOST, ok: false, problems: ["WSL is not installed"], devices: [], targets: [] },
      "/api/testlab/jobs": [],
    });
    render(<RunTests />);
    expect(await screen.findByText("WSL is not installed")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Run on/ })).toBeNull();
  });
});

describe("TestJobView", () => {
  it("shows stages, output and the imported run", async () => {
    const job: LabJob = {
      id: "j1", kind: "run", title: "CTS CtsGestureTestCases on emulator-5554", command: "cd ~ && ./cts-tradefed run ...",
      state: "done", stage: "imported", progress: null, error: null,
      result: { run_id: "r1", session_id: "s1", summary: { pass: 2, failed: 1 } },
      started_at: "t", finished_at: "t", elapsed_s: 95, line_count: 2, lines: ["Starting CtsGestureTestCases", "Invocation finished"],
    };
    mockFetch({ "/api/testlab/jobs/j1": job });
    render(<TestJobView id="j1" />);
    expect(await screen.findByText(/Invocation finished/)).toBeTruthy();
    expect(screen.getByText("open the test run").getAttribute("href")).toBe("#/testlab/run/r1");
    expect(screen.getByText(/2 passed, 1 failed/)).toBeTruthy();
  });

  it("parses the job route", () => {
    expect(parseHash("#/testlab/job/j%201")).toEqual({ page: "testjob", id: "j 1" });
  });
});
