import { vi } from "vitest";

type Handler = unknown | ((url: string, init?: RequestInit) => unknown);

/** Stub ``fetch`` with JSON answers chosen by URL prefix (longest prefix wins). */
export function mockFetch(routes: Record<string, Handler>) {
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input.toString();
    const key = Object.keys(routes)
      .filter((k) => url.startsWith(k))
      .sort((a, b) => b.length - a.length)[0];
    if (key === undefined) return new Response(JSON.stringify({ detail: `no mock for ${url}` }), { status: 404 });
    const handler = routes[key];
    const body = typeof handler === "function" ? (handler as (u: string, i?: RequestInit) => unknown)(url, init) : handler;
    if (body instanceof Error) throw body;
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}
