import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("App", () => {
  it("shows backend version when /api/health responds", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ status: "ok", version: "0.1.0.dev0" }), { status: 200 }),
      ),
    );
    render(<App />);
    expect(await screen.findByText("Backend 0.1.0.dev0")).toBeTruthy();
  });

  it("shows offline badge when backend is unreachable", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    render(<App />);
    expect(await screen.findByText(/Backend niedostępny/)).toBeTruthy();
  });
});
