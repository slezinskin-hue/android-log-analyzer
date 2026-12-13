import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { HalInfo, Lesson } from "../api";
import { mockFetch } from "../test-utils";
import { HalExplorer, Lessons, PRESET_EVENT } from "./TestLabLessons";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const LESSONS: Lesson[] = [
  {
    id: "first-module", title: "1. Your first CTS module", goal: "See the cycle", steps: ["Run it"],
    look_for: ["[instant]"], preset: { module: "CtsGestureTestCases" }, auto: true, done: true, proof_run: "r1",
  },
  {
    id: "one-test", title: "2. One test only", goal: "One test", steps: ["Put a test"],
    look_for: ["-t"], preset: { module: "CtsGestureTestCases", test: "a.B#c" }, auto: true, done: false, proof_run: null,
  },
  {
    id: "compare", title: "6. Compare two runs", goal: "Regressions", steps: ["Compare"],
    look_for: ["new failure"], preset: {}, auto: false, done: false, proof_run: null,
  },
];

describe("Lessons", () => {
  it("shows progress, proof and fills the run form", async () => {
    mockFetch({ "/api/testlab/lessons": LESSONS });
    render(<Lessons />);
    expect(await screen.findByText("1/3 done")).toBeTruthy();
    expect(screen.getByText("done by run r1").getAttribute("href")).toBe("#/testlab/run/r1");
    const seen: unknown[] = [];
    const listener = (e: Event) => seen.push((e as CustomEvent).detail);
    window.addEventListener(PRESET_EVENT, listener);
    fireEvent.click(screen.getByRole("button", { name: /CtsGestureTestCases \(one test\)/ }));
    window.removeEventListener(PRESET_EVENT, listener);
    expect(seen).toEqual([{ module: "CtsGestureTestCases", test: "a.B#c" }]);
    expect(screen.getByRole("button", { name: "Mark as done" })).toBeTruthy(); // manual lesson only
  });
});

describe("HalExplorer", () => {
  it("lists car HALs with their VTS module names", async () => {
    const hals: HalInfo[] = [
      { kind: "aidl", name: "android.hardware.automotive.vehicle.IVehicle/default", package: "android.hardware.automotive.vehicle",
        interface: "IVehicle", instance: "default", version: null, vts_module: "VtsHalAutomotiveVehicle_TargetTest", car: true },
      { kind: "aidl", name: "android.hardware.bluetooth.IBluetoothHci/default", package: "android.hardware.bluetooth",
        interface: "IBluetoothHci", instance: "default", version: null, vts_module: "VtsHalBluetooth_TargetTest", car: false },
    ];
    mockFetch({ "/api/testlab/hals": { serial: "emulator-5554", hals, counts: { aidl: 2, hidl: 0, car: 1 } } });
    render(<HalExplorer devices={["emulator-5554"]} />);
    fireEvent.click(screen.getByRole("button", { name: "Show HALs" }));
    expect(await screen.findByText("VtsHalAutomotiveVehicle_TargetTest")).toBeTruthy();
    expect(screen.queryByText("VtsHalBluetooth_TargetTest")).toBeNull();
    fireEvent.click(screen.getByLabelText(/car HALs only/));
    expect(screen.getByText("VtsHalBluetooth_TargetTest")).toBeTruthy();
  });
});
