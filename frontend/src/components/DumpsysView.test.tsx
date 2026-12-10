import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mockFetch } from "../test-utils";
import { DumpsysView } from "./DumpsysView";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const MEMINFO = {
  kind: "meminfo",
  metric: "pss",
  totals: { total_ram_kb: 4 * 1024 * 1024, free_ram_kb: 400 * 1024, status: "critical" },
  processes: [
    { name: "system", pid: 1200, kb: 400 * 1024, activities: false, user: 0 },
    { name: "com.example.launcher", pid: 2100, kb: 220 * 1024, activities: true, user: 0 },
  ],
  by_oom: [{ name: "Native", kb: 700 * 1024 }],
  by_category: [],
};

describe("DumpsysView", () => {
  it("shows the newest section as a structured summary and can filter and switch to raw", async () => {
    mockFetch({
      "/api/sessions/s1/dumpsys/1/parsed": MEMINFO,
      "/api/sessions/s1/dumpsys/1": "Applications Memory Usage (in Kilobytes):\nTotal RAM: 4,194,304K",
      "/api/sessions/s1/dumpsys": {
        sections: [
          { index: 0, service: "cpuinfo", source_file: "dumpsys/a.txt", start_line: 1, end_line: 5, time: "2026-12-10 10:00:00", size: 300, kind: "cpuinfo" },
          { index: 1, service: "meminfo", source_file: "dumpsys/b.txt", start_line: 1, end_line: 9, time: "2026-12-10 10:01:00", size: 900, kind: "meminfo" },
        ],
        errors: [{ time: "2026-12-10T10:02:00", service: "car_service", file: "", size: 0, error: "not found" }],
      },
    });
    render(<DumpsysView id="s1" count={2} />);
    expect(await screen.findByText("com.example.launcher")).toBeTruthy();
    expect(screen.getByText("400 MB (10%)")).toBeTruthy();
    expect(screen.getByText("critical")).toBeTruthy();
    expect(screen.getByText("car_service")).toBeTruthy();

    fireEvent.change(screen.getByPlaceholderText("Filter rows…"), { target: { value: "launcher" } });
    expect(screen.queryByText("system")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Raw" }));
    fireEvent.change(screen.getByPlaceholderText(/Show only lines/), { target: { value: "" } });
    expect(await screen.findByText(/Applications Memory Usage/)).toBeTruthy();
  });

  it("explains when there is no data", async () => {
    mockFetch({ "/api/sessions/s1/dumpsys": { sections: [], errors: [] } });
    render(<DumpsysView id="s1" count={0} />);
    expect(await screen.findByText(/No dumpsys data yet/)).toBeTruthy();
  });
});
