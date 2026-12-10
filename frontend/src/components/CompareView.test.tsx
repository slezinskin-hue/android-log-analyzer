import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { CompareData, CompareSide } from "../api";
import { mockFetch } from "../test-utils";
import { CompareView } from "./CompareView";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function side(id: string, score: number, grade: CompareSide["health"]["grade"]): CompareSide {
  return {
    session_id: id,
    inputs: [`C:\\logs\\${id}.txt`],
    build: null,
    start_ts: null,
    end_ts: null,
    duration: "5 min",
    entries: 1000,
    boots: 1,
    boots_completed: 1,
    enable_screen_ms_median: 20000,
    errors_per_1000: 1.5,
    findings: 2,
    health: { score, grade, by_category: {} },
  };
}

const DATA: CompareData = {
  base: side("ok", 94, "good"),
  new: side("fail", 66, "poor"),
  summary: { new: 1, same: 1 },
  findings: [
    {
      id: "car.service_restart:all", status: "new", rule_id: "car.service_restart", category: "car",
      title: "CarService died or was restarted", severity: "high", base_severity: null,
      new_severity: "high", base_count: 0, new_count: 1,
    },
    {
      id: "boot.incomplete:0", status: "same", rule_id: "boot.incomplete", category: "boot",
      title: "Boot #0 did not complete", severity: "medium", base_severity: "medium",
      new_severity: "medium", base_count: 1, new_count: 1,
    },
  ],
  tags: [
    { tag: "VehicleHal", errors: true, change: "new", factor: null, base_count: 0, new_count: 4, base_share: 0, new_share: 0.4 },
  ],
  levels: { info: [900, 880], error: [1, 5] },
};

describe("CompareView", () => {
  it("shows both sides, changed findings and tags; filters by status", async () => {
    const fetchMock = mockFetch({ "/api/compare": DATA });
    render(<CompareView base="ok" newer="fail" />);
    expect(await screen.findByText("CarService died or was restarted")).toBeTruthy();
    expect(String(fetchMock.mock.calls[0]?.[0])).toBe("/api/compare?base=ok&new=fail");
    expect(screen.getByText("94/100 (good)")).toBeTruthy();
    expect(screen.getByText("66/100 (poor)")).toBeTruthy();
    expect(screen.queryByText("Boot #0 did not complete")).toBeNull(); // "same" hidden by default
    fireEvent.click(screen.getByRole("button", { name: "same: 1" }));
    expect(screen.getByText("Boot #0 did not complete")).toBeTruthy();
    expect(screen.getByText("VehicleHal")).toBeTruthy();
    expect(screen.getByRole("link", { name: "HTML comparison" }).getAttribute("href")).toContain("format=html");
  });

  it("reports errors", async () => {
    mockFetch({});
    render(<CompareView base="a" newer="b" />);
    expect(await screen.findByText(/Comparison failed/)).toBeTruthy();
  });
});
