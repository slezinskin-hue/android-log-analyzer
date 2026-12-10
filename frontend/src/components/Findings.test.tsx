import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { FindingData } from "../api";
import { mockFetch } from "../test-utils";
import { Findings } from "./Findings";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function finding(over: Partial<FindingData>): FindingData {
  return {
    id: "r:x",
    rule_id: "crash.java",
    category: "crash",
    severity: "high",
    title: "Crash com.example: NullPointerException",
    description: "Thread: main",
    hint: "A null object was dereferenced.",
    signature: "x",
    count: 2,
    process: "com.example",
    first_ts: "2026-12-10 08:00:21.731",
    last_ts: "2026-12-10 08:05:00.000",
    evidence: [{ source_file: "logcat.txt", start_line: 10, end_line: 11 }],
    ...over,
  };
}

const FINDINGS = [
  finding({}),
  finding({ id: "r:y", severity: "low", title: "LMK killed cached processes", category: "memory", rule_id: "memory.lmk" }),
];

describe("Findings", () => {
  it("shows details and evidence lines and jumps to the log", async () => {
    mockFetch({
      "/api/sessions/s1/lines": {
        rows: [
          { id: 1, line_no: 10, ts_raw: "12-10 08:00:21.731", level: 6, tag: "AndroidRuntime", message: "FATAL EXCEPTION: main" },
        ],
      },
    });
    const onShow = vi.fn();
    render(<Findings id="s1" findings={FINDINGS} onShowInLog={onShow} />);
    expect(screen.getByText("A null object was dereferenced.")).toBeTruthy(); // high: open by default
    expect(await screen.findByText(/FATAL EXCEPTION: main/)).toBeTruthy();
    fireEvent.click(screen.getByText("Show in log"));
    expect(onShow).toHaveBeenCalledWith({ source_file: "logcat.txt", start_line: 10, end_line: 11 });
  });

  it("copies a finding as Jira text", async () => {
    const fetchMock = mockFetch({
      "/api/sessions/s1/lines": { rows: [] },
      "/api/sessions/s1/export": "h3. [HIGH] Crash",
    });
    const writeText = vi.fn(async () => undefined);
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    render(<Findings id="s1" findings={FINDINGS} onShowInLog={vi.fn()} />);
    fireEvent.click(screen.getByText("Copy for Jira"));
    expect(await screen.findByText("Copied for Jira")).toBeTruthy();
    expect(writeText).toHaveBeenCalledWith("h3. [HIGH] Crash");
    const url = String(fetchMock.mock.calls.find((c) => String(c[0]).includes("/export"))?.[0]);
    expect(url).toContain("format=jira");
    expect(url).toContain(`finding=${encodeURIComponent(FINDINGS[0]!.id)}`);
  });

  it("marks a finding as known and hides known ones", async () => {
    const fetchMock = mockFetch({
      "/api/sessions/s1/lines": { rows: [] },
      "/api/known": { id: "x", reason: "BUG-1" },
    });
    vi.stubGlobal("prompt", () => "BUG-1");
    render(<Findings id="s1" findings={FINDINGS} onShowInLog={vi.fn()} />);
    fireEvent.click(screen.getByText("Mark as known"));
    expect(await screen.findByText("Marked as known")).toBeTruthy();
    const call = fetchMock.mock.calls.find((c) => String(c[0]) === "/api/known");
    expect(call?.[1]?.method).toBe("POST");
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ finding_id: FINDINGS[0]!.id, reason: "BUG-1" });
    expect(screen.getByText("known")).toBeTruthy();
    fireEvent.click(screen.getByLabelText(/Hide known/));
    expect(screen.queryByText("Unmark known")).toBeNull();
  });

  it("shows known findings from the report and can unmark them", async () => {
    const fetchMock = mockFetch({ "/api/sessions/s1/lines": { rows: [] }, "/api/known": { removed: "x" } });
    render(<Findings id="s1" findings={[{ ...FINDINGS[0]!, known: "BUG-7" }]} onShowInLog={vi.fn()} />);
    expect(screen.getByText("known").getAttribute("title")).toBe("Known problem: BUG-7");
    fireEvent.click(screen.getByText("Unmark known"));
    expect(await screen.findByText("No longer a known problem")).toBeTruthy();
    expect(fetchMock.mock.calls.some((c) => c[1]?.method === "DELETE")).toBe(true);
  });

  it("filters by severity and text", () => {
    mockFetch({ "/api/sessions/s1/lines": { rows: [] } });
    render(<Findings id="s1" findings={FINDINGS} onShowInLog={() => undefined} />);
    expect(screen.getByText("LMK killed cached processes")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "low: 1" }));
    expect(screen.queryByText("LMK killed cached processes")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "low: 1" }));
    fireEvent.change(screen.getByPlaceholderText(/Filter findings/), { target: { value: "memory" } });
    expect(screen.queryByText("Crash com.example: NullPointerException")).toBeNull();
    expect(screen.getByText("LMK killed cached processes")).toBeTruthy();
  });
});
