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
  related?: string[];
}

export interface TimelineEvent {
  ts: string;
  ts_ns: number;
  lane: string;
  kind: string;
  label: string;
  finding_id: string | null;
}

export interface DeviceInfo {
  build_fingerprint?: string | null;
  manufacturer?: string | null;
  model?: string | null;
  android_version?: string | null;
  sdk_int?: number | null;
  timezone?: string | null;
  kernel_version?: string | null;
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
  timeline: TimelineEvent[];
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
  sections?: number;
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

export interface DumpsysSectionInfo {
  index: number;
  service: string;
  source_file: string;
  start_line: number;
  end_line: number;
  time: string | null;
  size: number;
  kind: string | null;
}

export interface DumpsysList {
  sections: DumpsysSectionInfo[];
  errors: Snapshot[];
}

export interface MemProcess {
  name: string;
  pid: number;
  kb: number;
  activities: boolean;
  user: number;
}

export interface MeminfoParsed {
  kind: "meminfo";
  metric: "pss" | "rss";
  totals: {
    total_ram_kb?: number;
    free_ram_kb?: number;
    used_ram_kb?: number;
    lost_ram_kb?: number;
    zram_physical_kb?: number;
    swap_used_kb?: number;
    swap_total_kb?: number;
    status?: string | null;
  };
  processes: MemProcess[];
  by_oom: { name: string; kb: number }[];
  by_category: { name: string; kb: number }[];
}

export interface CpuinfoParsed {
  kind: "cpuinfo";
  load: [number, number, number] | null;
  window: { from_ms: number; to_ms: number; span: string | null } | null;
  processes: { pid: number; name: string; pct: number; user: number; kernel: number; state: string }[];
  total: Record<string, number> | null;
}

export interface GfxApp {
  pid: number;
  name: string;
  frames: number;
  janky?: number;
  janky_pct?: number;
  p50?: number;
  p90?: number;
  p95?: number;
  p99?: number;
  slow_ui_thread?: number;
  deadline_missed?: number;
}

export interface GfxinfoParsed {
  kind: "gfxinfo";
  apps: GfxApp[];
}

export interface PackageInfo {
  name: string;
  version_name?: string;
  version_code?: number;
  target_sdk?: number;
  system: boolean;
  first_install?: string;
  last_update?: string;
  installer?: string | null;
  code_path?: string;
}

export interface PackageParsed {
  kind: "package";
  packages: PackageInfo[];
}

export interface ActivityParsed {
  kind: "activity";
  resumed: string | null;
  focused: string | null;
  lru: { index: number; adj: string; state: string; pid: number; name: string; uid: string; reason: string | null }[];
}

export type DumpsysParsed =
  | MeminfoParsed
  | CpuinfoParsed
  | GfxinfoParsed
  | PackageParsed
  | ActivityParsed
  | { kind: "generic"; lines?: number; error?: string };

export interface Series {
  name: string;
  values: (number | null)[];
}

export interface Trends {
  memory: {
    times: string[];
    metric: string | null;
    total_ram_kb: number | null;
    free_ram_kb: (number | null)[];
    processes: Series[];
  };
  cpu: { times: string[]; total_pct: (number | null)[]; processes: Series[] };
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
  dumpsys: (id: string) => request<DumpsysList>(`${s(id)}/dumpsys`),
  dumpsysText: (id: string, index: number) => request<string>(`${s(id)}/dumpsys/${index}`),
  dumpsysParsed: (id: string, index: number) => request<DumpsysParsed>(`${s(id)}/dumpsys/${index}/parsed`),
  trends: (id: string) => request<Trends>(`${s(id)}/trends`),
  reportUrl: (id: string, anonymize = false) => `${s(id)}/report.html${anonymize ? "?anonymize=true" : ""}`,
  exportFinding: (id: string, findingId: string, format: "jira" | "markdown") =>
    request<string>(`${s(id)}/export?${new URLSearchParams({ finding: findingId, format })}`),
};

/** Kept for the backend badge in the header. */
export const fetchHealth = api.health;
