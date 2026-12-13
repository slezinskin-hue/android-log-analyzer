import { useEffect, useState } from "react";

export type Tab = "overview" | "findings" | "timeline" | "log" | "dumpsys";
export const TABS: Tab[] = ["overview", "findings", "timeline", "log", "dumpsys"];

export type Route =
  | { page: "home" }
  | { page: "session"; id: string; tab: Tab }
  | { page: "compare"; base: string; new: string }
  | { page: "testlab" }
  | { page: "testrun"; id: string }
  | { page: "testjob"; id: string }
  | { page: "testcompare"; base: string; new: string };

export function parseHash(hash: string): Route {
  const parts = hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  if (parts[0] === "session" && parts[1]) {
    const tab = (TABS as string[]).includes(parts[2] ?? "") ? (parts[2] as Tab) : "overview";
    return { page: "session", id: decodeURIComponent(parts[1]), tab };
  }
  if (parts[0] === "compare" && parts[1] && parts[2]) {
    return { page: "compare", base: decodeURIComponent(parts[1]), new: decodeURIComponent(parts[2]) };
  }
  if (parts[0] === "testlab") {
    if (parts[1] === "run" && parts[2]) return { page: "testrun", id: decodeURIComponent(parts[2]) };
    if (parts[1] === "job" && parts[2]) return { page: "testjob", id: decodeURIComponent(parts[2]) };
    if (parts[1] === "compare" && parts[2] && parts[3]) {
      return { page: "testcompare", base: decodeURIComponent(parts[2]), new: decodeURIComponent(parts[3]) };
    }
    return { page: "testlab" };
  }
  return { page: "home" };
}

export const TESTLAB_HREF = "#/testlab";

export function testRunHref(id: string): string {
  return `#/testlab/run/${encodeURIComponent(id)}`;
}

export function testJobHref(id: string): string {
  return `#/testlab/job/${encodeURIComponent(id)}`;
}

export function testCompareHref(base: string, newer: string): string {
  return `#/testlab/compare/${encodeURIComponent(base)}/${encodeURIComponent(newer)}`;
}

export function compareHref(base: string, newer: string): string {
  return `#/compare/${encodeURIComponent(base)}/${encodeURIComponent(newer)}`;
}

export function sessionHref(id: string, tab: Tab = "overview"): string {
  return `#/session/${encodeURIComponent(id)}/${tab}`;
}

export function navigate(href: string): void {
  window.location.hash = href;
}

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parseHash(window.location.hash));
  useEffect(() => {
    const onChange = () => setRoute(parseHash(window.location.hash));
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}
