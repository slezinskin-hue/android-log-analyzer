import { useCallback, useEffect, useRef, useState } from "react";
import { api, type HostStatus, type LabJob } from "../api";
import { navigate, testJobHref, testRunHref, sessionHref, TESTLAB_HREF } from "../route";
import { HalExplorer, PRESET_EVENT } from "./TestLabLessons";

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** Small modules that finish in minutes: good first runs. Names checked with "list modules". */
export const PRESETS: { module: string; why: string }[] = [
  { module: "CtsGestureTestCases", why: "tiny module, the whole Tradefed cycle in a few minutes" },
  { module: "CtsCarTestCases", why: "the car API (android.car): what AAOS adds to Android" },
  { module: "CtsCarBuiltinApiTestCases", why: "car APIs used by built-in car apps" },
  { module: "CtsUtilTestCases", why: "plain Java utilities: fast and mostly passing" },
];

export function RunTests() {
  const [host, setHost] = useState<HostStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [jobs, setJobs] = useState<LabJob[]>([]);

  const load = useCallback(async (refresh = false) => {
    try {
      setHost(await api.labHost(refresh));
      setJobs(await api.labJobs());
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const running = jobs.find((j) => j.state === "running");

  return (
    <section className="panel">
      <div className="row space-between">
        <h2>Run tests on an emulator</h2>
        <button type="button" className="link" onClick={() => void load(true)}>
          Refresh
        </button>
      </div>
      <p className="muted small">
        Tradefed runs on Linux (WSL on Windows). Running tests <strong>installs apps and changes settings</strong> on
        the device, so only emulators are offered, never the devices of a shared bench.
      </p>
      {error && <p className="error-text">{error}</p>}
      {!host ? (
        <p className="muted">Checking the Linux host…</p>
      ) : (
        <>
          <HostCard host={host} />
          {running && (
            <p className="notice">
              Running: <a href={testJobHref(running.id)}>{running.title}</a>
            </p>
          )}
          <Suites host={host} busy={!!running} />
          {host.ok && <RunForm host={host} busy={!!running} />}
          <HalExplorer devices={host.devices} />
          {jobs.length > 0 && (
            <>
              <h3>Recent jobs</h3>
              <ul className="tl-jobs">
                {jobs.slice(0, 8).map((j) => (
                  <li key={j.id}>
                    <a href={testJobHref(j.id)}>{j.title}</a> <span className={`state state-${j.state}`}>{j.state}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
    </section>
  );
}

function HostCard({ host }: { host: HostStatus }) {
  return (
    <table className="table kv">
      <tbody>
        <tr>
          <td>Linux host</td>
          <td>
            {host.platform === "wsl" ? `WSL · ${host.distro}` : host.platform ?? "?"} ·{" "}
            {host.ok ? <span className="tl-pass">ready</span> : <span className="tl-fail">not ready</span>}
            {host.problems.map((p) => (
              <div key={p} className="error-text small">
                {p}
              </div>
            ))}
          </td>
        </tr>
        <tr>
          <td>Java · adb</td>
          <td className="small">
            {host.java || "-"} · {host.adb || "-"}
          </td>
        </tr>
        <tr>
          <td>Emulators</td>
          <td>
            {host.targets.length ? host.targets.join(", ") : <span className="muted">none running</span>}
            {host.devices.length > host.targets.length && (
              <div className="muted small">
                Other devices are not offered: {host.devices.filter((d) => !host.targets.includes(d)).join(", ")}
              </div>
            )}
          </td>
        </tr>
      </tbody>
    </table>
  );
}

function Suites({ host, busy }: { host: HostStatus; busy: boolean }) {
  const [error, setError] = useState<string | null>(null);
  const download = async (id: string, sizeMb: number) => {
    if (!window.confirm(`Download ${id} (${(sizeMb / 1024).toFixed(1)} GB) from dl.google.com to the Linux host?`)) return;
    try {
      const job = await api.labDownload(id);
      navigate(testJobHref(job.id));
    } catch (e) {
      setError(errorText(e));
    }
  };
  return (
    <>
      <h3>Suites</h3>
      <table className="table">
        <tbody>
          {host.catalog.map((s) => (
            <tr key={s.id}>
              <td>
                <strong>
                  {s.name} {s.version}
                </strong>
                <div className="muted small">{s.description}</div>
              </td>
              <td className="num">
                {s.installed ? (
                  <span className="tl-pass">installed</span>
                ) : (
                  <button type="button" disabled={busy || !host.ok} onClick={() => void download(s.id, s.size_mb)}>
                    Download {(s.size_mb / 1024).toFixed(1)} GB
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {error && <p className="error-text">{error}</p>}
    </>
  );
}

function RunForm({ host, busy }: { host: HostStatus; busy: boolean }) {
  const installed = host.catalog.filter((s) => s.installed);
  const [suite, setSuite] = useState(installed[0]?.id ?? "");
  const [serial, setSerial] = useState(host.targets[0] ?? "");
  const [module, setModule] = useState(PRESETS[0]?.module ?? "");
  const [test, setTest] = useState("");
  const [bugreport, setBugreport] = useState(false);
  const [command, setCommand] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const onPreset = (e: Event) => {
      const preset = (e as CustomEvent<{ module?: string; test?: string }>).detail;
      if (preset.module) setModule(preset.module);
      setTest(preset.test ?? "");
    };
    window.addEventListener(PRESET_EVENT, onPreset);
    return () => window.removeEventListener(PRESET_EVENT, onPreset);
  }, []);

  useEffect(() => {
    if (!suite || !serial || !module) {
      setCommand(null);
      return;
    }
    const t = window.setTimeout(() => {
      api
        .labCommand(suite, serial, module, test, bugreport)
        .then((c) => {
          setCommand(c.command);
          setError(null);
        })
        .catch((e: unknown) => {
          setCommand(null);
          setError(errorText(e));
        });
    }, 250);
    return () => window.clearTimeout(t);
  }, [suite, serial, module, test, bugreport]);

  if (!installed.length) return <p className="muted">Download a suite to run tests.</p>;
  if (!host.targets.length) {
    return <p className="muted">Start an emulator (Android Studio → Device Manager, or emulator -avd …) and refresh.</p>;
  }

  const start = async () => {
    try {
      const job = await api.labRun(suite, serial, module, test, bugreport);
      navigate(testJobHref(job.id));
    } catch (e) {
      setError(errorText(e));
    }
  };

  return (
    <>
      <h3 id="tl-run-form">New run</h3>
      <div className="row">
        <label>
          <span className="small muted">Suite</span>
          <select value={suite} onChange={(e) => setSuite(e.target.value)}>
            {installed.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name} {s.version}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span className="small muted">Emulator</span>
          <select value={serial} onChange={(e) => setSerial(e.target.value)}>
            {host.targets.map((d) => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </select>
        </label>
        <label className="grow">
          <span className="small muted">Module</span>
          <input list="tl-presets" value={module} onChange={(e) => setModule(e.target.value.trim())} />
          <datalist id="tl-presets">
            {PRESETS.map((p) => (
              <option key={p.module} value={p.module}>
                {p.why}
              </option>
            ))}
          </datalist>
        </label>
      </div>
      <div className="row">
        <label className="grow">
          <span className="small muted">One test (optional): Class#method</span>
          <input value={test} placeholder="android.gesture.cts.GestureTest#testGetStrokes" onChange={(e) => setTest(e.target.value.trim())} />
        </label>
        <label className="small">
          <input type="checkbox" checked={bugreport} onChange={(e) => setBugreport(e.target.checked)} /> bugreport for each
          failure
        </label>
      </div>
      <ul className="muted small">
        {PRESETS.map((p) => (
          <li key={p.module}>
            <button type="button" className="link" onClick={() => setModule(p.module)}>
              {p.module}
            </button>
            : {p.why}
          </li>
        ))}
      </ul>
      {command && (
        <p className="small">
          Will run on the Linux host: <code className="tl-cmd">{command}</code>
        </p>
      )}
      <button type="button" className="primary" disabled={busy || !command} onClick={() => void start()}>
        Run on {serial}
      </button>
      {error && <p className="error-text">{error}</p>}
    </>
  );
}

const RUN_STAGES = ["starting", "preconditions", "installing", "running", "collecting", "reporting", "importing", "imported"];

export function TestJobView({ id }: { id: string }) {
  const [job, setJob] = useState<LabJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const out = useRef<HTMLPreElement>(null);
  const [follow, setFollow] = useState(true);

  useEffect(() => {
    let timer: number | undefined;
    const load = () =>
      api
        .labJob(id)
        .then((j) => {
          setJob(j);
          if (j.state === "running") timer = window.setTimeout(load, 1000);
        })
        .catch((e: unknown) => setError(errorText(e)));
    void load();
    return () => window.clearTimeout(timer);
  }, [id]);

  useEffect(() => {
    if (follow && out.current) out.current.scrollTop = out.current.scrollHeight;
  }, [job, follow]);

  if (error) return <div className="notice error">{error}</div>;
  if (!job) return <p className="muted">Loading…</p>;
  const runId = job.result.run_id;

  return (
    <main className="testrun">
      <p>
        <a href={TESTLAB_HREF}>← Test Lab</a>
      </p>
      <div className="row space-between">
        <h1>{job.title}</h1>
        {job.state === "running" && (
          <button type="button" onClick={() => void api.labStop(job.id).then(setJob)}>
            Stop
          </button>
        )}
      </div>
      <p>
        <span className={`state state-${job.state}`}>{job.state}</span> · {job.elapsed_s} s
        {job.error && <span className="error-text"> · {job.error}</span>}
      </p>
      <p className="small">
        <code className="tl-cmd">{job.command}</code>
      </p>
      {job.kind !== "download" ? (
        <ol className="tl-stages">
          {RUN_STAGES.map((s) => {
            const at = RUN_STAGES.indexOf(job.stage);
            const i = RUN_STAGES.indexOf(s);
            return (
              <li key={s} className={i < at || job.stage === "imported" ? "done" : i === at ? "current" : ""}>
                {s}
              </li>
            );
          })}
        </ol>
      ) : null}
      {job.kind !== "download" && job.result.tests_total ? (
        <div className="tl-progress" role="progressbar" aria-valuenow={Math.round((job.progress ?? 0) * 100)}>
          <div style={{ width: `${Math.round((job.progress ?? 0) * 100)}%` }} />
          <span>
            {job.result.tests_done}/{job.result.tests_total} tests in the current module
          </span>
        </div>
      ) : null}
      {job.kind !== "download" ? null : (
        <div className="tl-progress" role="progressbar" aria-valuenow={Math.round((job.progress ?? 0) * 100)}>
          <div style={{ width: `${Math.round((job.progress ?? 0) * 100)}%` }} />
          <span>
            {job.stage || "starting"} {job.progress !== null ? `${Math.round(job.progress * 100)}%` : ""}
          </span>
        </div>
      )}
      {job.result.retry && (
        <div className="notice">
          <strong>Retry:</strong> <span className="tl-pass">{job.result.retry.flaky.length} passed this time (flaky)</span> ·{" "}
          <span className="tl-fail">{job.result.retry.failed_again.length} failed again</span>
          {job.result.retry.not_run.length > 0 && <> · {job.result.retry.not_run.length} not run</>}
          <ul className="small">
            {job.result.retry.flaky.map((n) => (
              <li key={n}>
                <span className="tl-pass">flaky</span> {n}
              </li>
            ))}
            {job.result.retry.failed_again.map((n) => (
              <li key={n}>
                <span className="tl-fail">again</span> {n}
              </li>
            ))}
          </ul>
        </div>
      )}
      {runId && (
        <p className="notice">
          Result imported: <a href={testRunHref(runId)}>open the test run</a>
          {job.result.summary && (
            <>
              {" "}
              · {job.result.summary.pass ?? 0} passed, {job.result.summary.failed ?? 0} failed
            </>
          )}
          {job.result.session_id && (
            <>
              {" "}
              · <a href={sessionHref(job.result.session_id, "findings")}>failure logs in the analyzer</a>
            </>
          )}
        </p>
      )}
      <div className="row space-between">
        <h2>Output</h2>
        <label className="small">
          <input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> follow
        </label>
      </div>
      <pre ref={out} className="tl-output">
        {job.lines.join("\n")}
      </pre>
    </main>
  );
}
