export type Severity = "critical" | "high" | "medium" | "low" | "info";
export const SEVERITIES: Severity[] = ["critical", "high", "medium", "low", "info"];

export interface Health {
  status: string;
  version: string;
}

export interface Evidence {
  source_file: string;
  start_line: number;
  end_line: number;
}

export interface FindingData {
  id: string;
  rule_id: string;
  category: string;
  severity: Severity;
  title: string;
  description: string;
  hint: string | null;
  signature: string;
  count: number;
  process: string | null;
  first_ts: string | null;
  last_ts: string | null;
  evidence: Evidence[];
}

export interface DeviceInfo {
  build_fingerprint?: string | null;
  manufacturer?: string | null;
  model?: string | null;
  android_version?: string | null;
  sdk_int?: number | null;
  timezone?: string | null;
}

export interface BootData {
  boot_id: number;
  started_in_log: boolean;
  start_ts: string;
  end_ts: string;
  entries: number;
  enable_screen_ms: number | null;
  boot_completed: boolean;
  source_file: string;
  first_line: number;
}

export interface InputData {
  path: string;
  kind: string | null;
  format: string | null;
  encoding: string | null;
  lines_total: number;
  lines_parsed: number;
  lines_continuation: number;
  lines_skipped: number;
  note: string | null;
}

export interface Report {
  session: {
    id: string;
    clock: string | null;
    start_ts: string;
    end_ts: string;
    duration: string | null;
    entries: number;
    boots: number;
    device: DeviceInfo;
  };
  inputs: InputData[];
  boots: BootData[];
  summary: { findings: number; by_severity: Partial<Record<Severity, number>> };
  findings: FindingData[];
  stats: {
    levels: Record<string, number>;
    top_tags: [string, number][];
    top_error_tags: [string, number][];
    top_processes: [string, number][];
  };
}

export type SessionState =
  | "analyzing"
  | "ready"
  | "error"
  | "created"
  | "connecting"
  | "streaming"
  | "reconnecting"
  | "stopped";

export interface SessionStatus {
  id: string;
  kind: "file" | "live";
  state: SessionState;
  error: string | null;
  created_at?: string;
  files?: string[];
  serial?: string;
  lines: number;
  rate?: number;
  findings: number;
  version: number;
  gaps?: { time: string; after_line: number; reason: string }[];
  snapshots?: number;
  dumpsys_services?: string[];
  dumpsys_interval_s?: number;
  device?: DeviceInfo;
  directory?: string;
}

export interface SessionDetail {
  status: SessionStatus;
  report: Report | null;
}

export interface LogRow {
  id: number;
  line_no: number;
  ts_raw: string;
  ts_ns: number | null;
  boot_id: number | null;
  buffer: string;
  level: number;
  pid: number | null;
  tid: number | null;
  uid: string | null;
  process: string | null;
  tag: string;
  message: string;
  source_file: string;
}

export interface LogPage {
  total: number;
  offset: number;
  rows: LogRow[];
}

export interface Device {
  serial: string;
  state: string;
  model: string | null;
  product: string | null;
  transport: string;
  ready: boolean;
}

export interface Snapshot {
  time: string;
  service: string;
  file: string;
  size: number;
  error: string | null;
}

export interface RateBucket {
  minute: number;
  total: number;
  errors: number;
}

export const ACTIVE_STATES: SessionState[] = ["analyzing", "created", "connecting", "streaming", "reconnecting"];

export function isActive(status: SessionStatus | null | undefined): boolean {
  return !!status && ACTIVE_STATES.includes(status.state);
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    let message = `HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === "string") message = body.detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(message, res.status);
  }
  const type = res.headers.get("content-type") ?? "";
  return (type.includes("application/json") ? await res.json() : await res.text()) as T;
}

function post<T>(url: string, body?: unknown): Promise<T> {
  return request<T>(url, {
    method: "POST",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

const s = (id: string) => `/api/sessions/${encodeURIComponent(id)}`;

export const api = {
  health: (signal?: AbortSignal) => request<Health>("/api/health", { signal }),
  devices: () => request<{ error: string | null; devices: Device[] }>("/api/devices"),
  connect: (address: string) => post<{ message: string }>("/api/devices/connect", { address }),
  sessions: () => request<SessionStatus[]>("/api/sessions"),
  upload: (files: File[]) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    return request<SessionStatus>("/api/sessions", { method: "POST", body: form });
  },
  startLive: (serial: string, dumpsysServices: string[], intervalS: number) =>
    post<SessionStatus>("/api/live", {
      serial,
      dumpsys_services: dumpsysServices,
      dumpsys_interval_s: intervalS,
    }),
  session: (id: string) => request<SessionDetail>(s(id)),
  status: (id: string) => request<SessionStatus>(`${s(id)}/status`),
  stop: (id: string) => post<SessionStatus>(`${s(id)}/stop`),
  logs: (id: string, q: string, offset: number, limit: number) =>
    request<LogPage>(`${s(id)}/logs?${new URLSearchParams({ q, offset: String(offset), limit: String(limit) })}`),
  locate: (id: string, sourceFile: string, line: number, q: string) =>
    request<{ index: number | null }>(
      `${s(id)}/logs/locate?${new URLSearchParams({ source_file: sourceFile, line: String(line), q })}`,
    ),
  lines: (id: string, ev: Evidence) =>
    request<{ rows: LogRow[] }>(
      `${s(id)}/lines?${new URLSearchParams({
        source_file: ev.source_file,
        start: String(ev.start_line),
        end: String(ev.end_line),
      })}`,
    ),
  rate: (id: string) => request<RateBucket[]>(`${s(id)}/rate`),
  dumpsys: (id: string) => request<Snapshot[]>(`${s(id)}/dumpsys`),
  dumpsysText: (id: string, index: number) => request<string>(`${s(id)}/dumpsys/${index}`),
  reportUrl: (id: string) => `${s(id)}/report.html`,
};

/** Kept for the backend badge in the header. */
export const fetchHealth = api.health;
