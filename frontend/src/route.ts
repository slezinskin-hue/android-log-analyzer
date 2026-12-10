import { useEffect, useState } from "react";

export type Tab = "overview" | "findings" | "timeline" | "log" | "dumpsys";
export const TABS: Tab[] = ["overview", "findings", "timeline", "log", "dumpsys"];

export type Route =
  | { page: "home" }
  | { page: "session"; id: string; tab: Tab }
  | { page: "compare"; base: string; new: string };

export function parseHash(hash: string): Route {
  const parts = hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  if (parts[0] === "session" && parts[1]) {
    const tab = (TABS as string[]).includes(parts[2] ?? "") ? (parts[2] as Tab) : "overview";
    return { page: "session", id: decodeURIComponent(parts[1]), tab };
  }
  if (parts[0] === "compare" && parts[1] && parts[2]) {
    return { page: "compare", base: decodeURIComponent(parts[1]), new: decodeURIComponent(parts[2]) };
  }
  return { page: "home" };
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
