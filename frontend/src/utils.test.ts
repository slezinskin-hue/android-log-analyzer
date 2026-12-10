import { describe, expect, it } from "vitest";
import { buildQuery, fileName, formatBytes, levelChar } from "./format";
import { compareHref, parseHash, sessionHref } from "./route";

describe("format", () => {
  it("builds the log query from level and text", () => {
    expect(buildQuery("", "")).toBe("");
    expect(buildQuery("E", "")).toBe("level:E");
    expect(buildQuery("W", "  tag:Bt* ")).toBe("level:W tag:Bt*");
  });

  it("maps levels and sizes", () => {
    expect([2, 3, 4, 5, 6, 7, 99].map(levelChar).join("")).toBe("VDIWEF?");
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(3 * 1024 * 1024)).toBe("3.0 MB");
    expect(fileName("C:\\x\\inputs\\logcat.txt")).toBe("logcat.txt");
    expect(fileName("logs.zip!dir/logcat.1")).toBe("logcat.1");
  });
});

describe("route", () => {
  it("parses and builds session routes", () => {
    expect(parseHash("")).toEqual({ page: "home" });
    expect(parseHash("#/session/abc")).toEqual({ page: "session", id: "abc", tab: "overview" });
    expect(parseHash("#/session/abc/log")).toEqual({ page: "session", id: "abc", tab: "log" });
    expect(parseHash("#/session/abc/bogus")).toEqual({ page: "session", id: "abc", tab: "overview" });
    expect(parseHash(sessionHref("a b", "findings"))).toEqual({ page: "session", id: "a b", tab: "findings" });
  });

  it("parses and builds compare routes", () => {
    expect(parseHash(compareHref("s 1", "s2"))).toEqual({ page: "compare", base: "s 1", new: "s2" });
    expect(parseHash("#/compare/only-one")).toEqual({ page: "home" });
  });
});
