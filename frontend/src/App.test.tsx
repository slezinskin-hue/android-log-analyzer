import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { mockFetch } from "./test-utils";

beforeEach(() => {
  window.location.hash = "";
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("App", () => {
  it("shows the backend version, both start options and connected devices", async () => {
    mockFetch({
      "/api/health": { status: "ok", version: "0.1.0.dev0" },
      "/api/devices": {
        error: null,
        devices: [
          { serial: "ABC123", state: "device", model: "Demo Phone", product: "demo", transport: "usb", ready: true },
          { serial: "10.0.0.5:5555", state: "offline", model: null, product: null, transport: "network", ready: false },
        ],
      },
      "/api/sessions": [],
    });
    render(<App />);
    expect(await screen.findByText("Backend 0.1.0.dev0")).toBeTruthy();
    expect(screen.getByText("Open log file")).toBeTruthy();
    expect(await screen.findByText("Demo Phone")).toBeTruthy();
    const radios = screen.getAllByRole("radio") as HTMLInputElement[];
    expect(radios.map((r) => [r.checked, r.disabled])).toEqual([
      [true, false], // the only ready device is preselected
      [false, true],
    ]);
  });

  it("shows how to start the backend when it is unreachable", async () => {
    mockFetch({ "/api/health": new TypeError("Failed to fetch") });
    render(<App />);
    expect(await screen.findByText(/Backend unavailable/)).toBeTruthy();
    expect(screen.getByText(/The backend is not running/)).toBeTruthy();
  });

  it("explains a missing adb", async () => {
    mockFetch({
      "/api/health": { status: "ok", version: "1" },
      "/api/devices": { error: "adb not found: install Android platform-tools", devices: [] },
      "/api/sessions": [],
    });
    render(<App />);
    expect(await screen.findByText(/adb not found/)).toBeTruthy();
  });
});
