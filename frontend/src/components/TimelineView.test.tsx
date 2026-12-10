import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { FindingData, TimelineEvent } from "../api";
import { mockFetch } from "../test-utils";
import { Findings } from "./Findings";
import { TimelineView } from "./TimelineView";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const S = 1e9;
const EVENTS: TimelineEvent[] = [
  { ts: "2026-12-10 10:00:00.000", ts_ns: 0, lane: "boot", kind: "boot_start", label: "Boot #0", finding_id: null },
  { ts: "2026-12-10 10:00:08.000", ts_ns: 8 * S, lane: "memory", kind: "lmk_kill", label: "LMK: com.example.bg1", finding_id: null },
  { ts: "2026-12-10 10:00:30.600", ts_ns: 30 * S, lane: "crash", kind: "anr", label: "ANR in com.example.nav", finding_id: "anr:x" },
];

function finding(id: string, title: string, related: string[] = []): FindingData {
  return {
    id,
    rule_id: id.split(":")[0] ?? id,
    category: "anr",
    severity: "high",
    title,
    description: "",
    hint: null,
    signature: "x",
    count: 1,
    process: null,
    first_ts: null,
    last_ts: null,
    evidence: [],
    related,
  };
}

describe("TimelineView", () => {
  it("lists events by lane, filters lanes and opens findings", () => {
    const onShow = vi.fn();
    render(<TimelineView events={EVENTS} findings={[finding("anr:x", "ANR in com.example.nav")]} onShowFinding={onShow} />);
    expect(screen.getByText("LMK: com.example.bg1")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Memory: 1" }));
    expect(screen.queryByText("LMK: com.example.bg1")).toBeNull();
    fireEvent.click(screen.getByText("ANR in com.example.nav"));
    expect(onShow).toHaveBeenCalledWith("anr:x");
  });

  it("names domain lanes from rules and keeps unknown lanes", () => {
    const domain: TimelineEvent[] = [
      { ts: "2026-12-10 10:00:00.000", ts_ns: 0, lane: "radio_custom", kind: "my.rule", label: "Tuner lost", finding_id: null },
      { ts: "2026-12-10 10:00:01.000", ts_ns: S, lane: "bluetooth", kind: "bt.adapter_state", label: "Bluetooth adapter: ON", finding_id: null },
      { ts: "2026-12-10 10:00:02.000", ts_ns: 2 * S, lane: "power", kind: "car.power.state", label: "Car power state: SUSPEND_ENTER", finding_id: null },
    ];
    render(<TimelineView events={domain} findings={[]} onShowFinding={vi.fn()} />);
    const chips = screen.getAllByRole("button").map((b) => b.textContent);
    expect(chips).toEqual(["Power: 1", "Bluetooth: 1", "radio_custom: 1"]);
  });

  it("explains an empty timeline", () => {
    render(<TimelineView events={[]} findings={[]} onShowFinding={() => undefined} />);
    expect(screen.getByText(/No timed events/)).toBeTruthy();
  });
});

describe("Findings related links", () => {
  it("shows related findings and asks to focus them", () => {
    mockFetch({ "/api/sessions/s1/lines": { rows: [] } });
    const onFocus = vi.fn();
    const findings = [
      finding("anr:x", "ANR in com.example.nav", ["anr.deadlock:y"]),
      finding("anr.deadlock:y", "Deadlock in com.example.nav", ["anr:x"]),
    ];
    render(<Findings id="s1" findings={findings} onShowInLog={() => undefined} onFocus={onFocus} />);
    const links = screen.getAllByRole("button", { name: "Deadlock in com.example.nav" });
    fireEvent.click(links[0] as HTMLElement);
    expect(onFocus).toHaveBeenCalledWith("anr.deadlock:y");
  });
});
