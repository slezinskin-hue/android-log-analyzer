import type { LogRow, Severity } from "./api";

const LEVEL_CHARS: Record<number, string> = { 2: "V", 3: "D", 4: "I", 5: "W", 6: "E", 7: "F", 8: "S" };

export function levelChar(level: number): string {
  return LEVEL_CHARS[level] ?? "?";
}

export const SEVERITY_RANK: Record<Severity, number> = {
  critical: 4,
  high: 3,
  medium: 2,
  low: 1,
  info: 0,
};

export function formatNumber(n: number): string {
  return n.toLocaleString("en-US");
}

export function formatKb(kb: number | null | undefined): string {
  if (kb === null || kb === undefined) return "-";
  if (kb >= 1024 * 1024) return `${(kb / 1024 / 1024).toFixed(1)} GB`;
  return `${Math.round(kb / 1024).toLocaleString("en-US")} MB`;
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

/** Combine the level dropdown with the free-text query. */
export function buildQuery(minLevel: string, query: string): string {
  return [minLevel ? `level:${minLevel}` : "", query.trim()].filter(Boolean).join(" ");
}

export function renderLine(row: LogRow): string {
  const pid = row.pid === null ? "" : String(row.pid).padStart(5);
  const tid = row.tid === null ? "" : String(row.tid).padStart(5);
  return `${row.ts_raw} ${pid} ${tid} ${levelChar(row.level)} ${row.tag}: ${row.message}`;
}

export function fileName(path: string): string {
  const parts = path.split(/[\\/!]/);
  return parts[parts.length - 1] || path;
}
