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
  /** Reason from the known-problems file, if this finding is a known problem. */
  known?: string | null;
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

export interface HealthScore {
  score: number;
  grade: "good" | "fair" | "poor" | "bad";
  by_category: Record<string, number>;
}

export interface CompareSide {
  session_id: string;
  inputs: string[];
  build: string | null;
  start_ts: string | null;
  end_ts: string | null;
  duration: string | null;
  entries: number;
  boots: number;
  boots_completed: number;
  enable_screen_ms_median: number | null;
  errors_per_1000: number;
  findings: number;
  health: HealthScore;
}

export type CompareStatus = "new" | "changed" | "gone" | "same";

export interface CompareRow {
  id: string;
  status: CompareStatus;
  rule_id: string;
  category: string;
  title: string;
  severity: Severity;
  base_severity: Severity | null;
  new_severity: Severity | null;
  base_count: number;
  new_count: number;
}

export interface CompareTag {
  tag: string;
  errors: boolean;
  change: "new" | "gone" | "more" | "less";
  factor: number | null;
  base_count: number;
  new_count: number;
  base_share: number;
  new_share: number;
}

export interface CompareData {
  base: CompareSide;
  new: CompareSide;
  summary: Partial<Record<CompareStatus, number>>;
  findings: CompareRow[];
  tags: CompareTag[];
  levels: Record<string, [number, number]>;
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
  /** Missing in reports saved by versions before the health score. */
  health?: HealthScore;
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

export interface ThermalParsed {
  kind: "thermalservice";
  status: number | null;
  status_name: string | null;
  override: boolean | null;
  hal_ready: boolean | null;
  temperatures: { name: string; type: string; value: number | null; status: number; status_name: string | null }[];
  cooling: { name: string; value: number }[];
}

export interface BluetoothParsed {
  kind: "bluetooth_manager";
  enabled: boolean | null;
  state: string | null;
  crash_count: number | null;
  ble_apps: number | null;
  bonded_devices: number | null;
  enable_log: { time: string; event: string }[];
}

export interface CarServiceParsed {
  kind: "car_service";
  services: string[];
  power_state: string | null;
  garage_mode: boolean | null;
  driving_state: string | null;
  current_user: number | null;
}

export interface AudioParsed {
  kind: "audio";
  focus: { package: string; gain: string | null; loss: string | null; usage: string | null }[];
  ringer_mode: string | null;
  streams: { name: string; muted: boolean | null; index: number | null; max: number | null; device: string | null }[];
}

export type DumpsysParsed =
  | ThermalParsed
  | BluetoothParsed
  | CarServiceParsed
  | AudioParsed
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

// -- Test Lab (CTS / VTS / CATBox results) ----------------------------------------------------

export interface TestRunSummary {
  id: string;
  imported_at: string | null;
  source: string[];
  session_id: string | null;
  retry_of?: string | null;
  suite: Record<string, string>;
  plan: string | null;
  command_line: string;
  start: string | null;
  devices: string;
  device: string;
  fingerprint: string;
  summary: Record<string, number>;
  modules: number;
  failures: number;
}

export interface LoggedFile {
  kind: string;
  name: string;
  url: string;
  stored: string | null;
}

export interface LinkedFinding {
  id: string;
  rule_id: string;
  severity: Severity;
  title: string;
}

export interface TestFailure {
  key: string;
  module: string;
  abi: string;
  test_case: string;
  test: string;
  status: string;
  message: string;
  stack: string;
  error_name: string | null;
  logs: LoggedFile[];
  findings: LinkedFinding[];
}

export interface TestModule {
  name: string;
  abi: string;
  runtime_ms: number;
  done: boolean;
  passed: number;
  total: number;
  failed: number;
  reason: Record<string, string> | null;
}

export interface TestRunDetail extends TestRunSummary {
  logs_state: string | null;
  run: {
    suite: Record<string, string>;
    attributes: Record<string, string>;
    build: Record<string, string>;
    summary: Record<string, number>;
    modules: TestModule[];
    failures: TestFailure[];
  };
}

export type TestChange = "new_failure" | "fixed" | "still_failing" | "new_test" | "removed";

export interface TestCompareData {
  summary: Record<TestChange, number>;
  rows: {
    change: TestChange;
    module: string;
    abi: string;
    test: string;
    base_status: string | null;
    new_status: string | null;
    message: string;
  }[];
  base: { id: string; summary: Record<string, number>; suite: Record<string, string>; build: Record<string, string> };
  new: { id: string; summary: Record<string, number>; suite: Record<string, string>; build: Record<string, string> };
}

export interface LearnContent {
  suites: { name: string; full: string; what: string; where: string }[];
  run_steps: { step: string; detail: string }[];
  statuses: { status: string; meaning: string }[];
  reading: string[];
  exercises: { title: string; detail: string }[];
  commands: { command: string; meaning: string }[];
  host: string;
}

export interface SuiteInfo {
  id: string;
  name: string;
  version: string;
  android: string;
  url: string;
  size_mb: number;
  description: string;
  installed: boolean;
}

export interface HostStatus {
  ok: boolean;
  platform?: string;
  distro?: string | null;
  problems: string[];
  java?: string;
  adb?: string;
  adb_server_socket?: string;
  devices: string[];
  targets: string[];
  catalog: SuiteInfo[];
}

export interface LabJob {
  id: string;
  kind: "download" | "run" | "retry";
  title: string;
  command: string;
  state: "running" | "done" | "failed" | "stopped";
  stage: string;
  progress: number | null;
  error: string | null;
  result: {
    run_id?: string;
    session_id?: string;
    summary?: Record<string, number>;
    tests_done?: number;
    tests_total?: number;
    retry_of?: string;
    retry?: RetryOutcome;
  };
  started_at: string;
  finished_at: string | null;
  elapsed_s: number;
  line_count: number;
  lines: string[];
}

export interface Lesson {
  id: string;
  title: string;
  goal: string;
  steps: string[];
  look_for: string[];
  preset: { module?: string; test?: string };
  auto: boolean;
  done: boolean;
  proof_run: string | null;
}

export interface HalInfo {
  kind: "aidl" | "hidl";
  name: string;
  package: string;
  interface: string;
  instance: string;
  version: string | null;
  vts_module: string;
  car: boolean;
}

export interface RetryOutcome {
  flaky: string[];
  failed_again: string[];
  not_run: string[];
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
  compare: (base: string, newer: string) =>
    request<CompareData>(`/api/compare?${new URLSearchParams({ base, new: newer })}`),
  compareUrl: (base: string, newer: string) =>
    `/api/compare?${new URLSearchParams({ base, new: newer, format: "html" })}`,
  reportUrl: (id: string, anonymize = false) => `${s(id)}/report.html${anonymize ? "?anonymize=true" : ""}`,
  markKnown: (findingId: string, reason: string) =>
    post<{ id: string; reason: string }>("/api/known", { finding_id: findingId, reason }),
  unmarkKnown: (f: Pick<FindingData, "id" | "rule_id" | "title" | "process">) =>
    request<{ removed: string }>(
      `/api/known?${new URLSearchParams({ finding: f.id, rule_id: f.rule_id, title: f.title, ...(f.process ? { process: f.process } : {}) })}`,
      { method: "DELETE" },
    ),
  exportFinding: (id: string, findingId: string, format: "jira" | "markdown") =>
    request<string>(`${s(id)}/export?${new URLSearchParams({ finding: findingId, format })}`),
  testRuns: () => request<TestRunSummary[]>("/api/testlab/runs"),
  testRun: (id: string) => request<TestRunDetail>(`/api/testlab/runs/${encodeURIComponent(id)}`),
  importTestRun: (files: File[]) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    return request<TestRunSummary>("/api/testlab/runs", { method: "POST", body: form });
  },
  compareTestRuns: (base: string, newer: string) =>
    request<TestCompareData>(`/api/testlab/compare?${new URLSearchParams({ base, new: newer })}`),
  learn: () => request<LearnContent>("/api/testlab/learn"),
  labHost: (refresh = false) => request<HostStatus>(`/api/testlab/host${refresh ? "?refresh=true" : ""}`),
  labCommand: (suite: string, serial: string, module: string, test: string, bugreport: boolean) =>
    request<{ command: string; allowed: boolean }>(
      `/api/testlab/command?${new URLSearchParams({ suite, serial, module, ...(test ? { test } : {}), bugreport: String(bugreport) })}`,
    ),
  labDownload: (suite: string) => post<LabJob>(`/api/testlab/suites/${encodeURIComponent(suite)}/download`),
  labRun: (suite: string, serial: string, module: string, test: string, bugreport: boolean) =>
    post<LabJob>("/api/testlab/jobs", { suite, serial, module, test: test || null, bugreport }),
  labJobs: () => request<LabJob[]>("/api/testlab/jobs"),
  labJob: (id: string) => request<LabJob>(`/api/testlab/jobs/${encodeURIComponent(id)}`),
  labStop: (id: string) => post<LabJob>(`/api/testlab/jobs/${encodeURIComponent(id)}/stop`),
  labRetry: (runId: string, serial: string) =>
    post<LabJob>(`/api/testlab/runs/${encodeURIComponent(runId)}/retry`, { serial, bugreport: false }),
  lessons: () => request<Lesson[]>("/api/testlab/lessons"),
  markLesson: (id: string, done: boolean) => post<Lesson[]>(`/api/testlab/lessons/${encodeURIComponent(id)}`, { done }),
  hals: (serial: string) =>
    request<{ serial: string; hals: HalInfo[]; counts: Record<string, number> }>(
      `/api/testlab/hals?${new URLSearchParams({ serial })}`,
    ),
};

/** Kept for the backend badge in the header. */
export const fetchHealth = api.health;
