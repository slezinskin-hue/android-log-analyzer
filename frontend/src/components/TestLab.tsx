import { useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  type LearnContent,
  type TestChange,
  type TestCompareData,
  type TestFailure,
  type TestRunDetail,
  type TestRunSummary,
} from "../api";
import { formatNumber } from "../format";
import { Lessons } from "./TestLabLessons";
import { RunTests } from "./TestLabRun";
import { navigate, sessionHref, testCompareHref, testJobHref, testRunHref, TESTLAB_HREF } from "../route";

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

function suiteLabel(suite: Record<string, string>): string {
  return [suite.name, suite.version].filter(Boolean).join(" ") || "unknown suite";
}

function Counts({ summary }: { summary: Record<string, number> }) {
  return (
    <span className="tl-counts">
      <span className="tl-pass">{formatNumber(summary.pass ?? 0)} passed</span>
      <span className="tl-fail">{formatNumber(summary.failed ?? 0)} failed</span>
      {!!summary.incomplete && <span className="tl-fail">{formatNumber(summary.incomplete)} incomplete</span>}
      {!!summary.assumption_failure && (
        <span className="muted">{formatNumber(summary.assumption_failure)} not applicable</span>
      )}
      {!!summary.ignored && <span className="muted">{formatNumber(summary.ignored)} ignored</span>}
    </span>
  );
}

// -- Test Lab home -----------------------------------------------------------------------------

export function TestLab() {
  const [runs, setRuns] = useState<TestRunSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .testRuns()
      .then(setRuns)
      .catch((e: unknown) => setError(errorText(e)));
  }, []);

  return (
    <main className="home">
      <section className="panel">
        <h1>Test Lab</h1>
        <p>
          Results of Google's test suites (CTS, VTS, CATBox, …) run by Trade Federation. Import a results zip or a{" "}
          <code>test_result.xml</code>, together with the run's <code>logs</code> folder zipped, to see each failed test
          with the findings from its logcat.
        </p>
      </section>
      <div className="home-grid">
        <ImportRun />
        <RunList runs={runs} error={error} />
      </div>
      <Lessons />
      <RunTests />
      <Learn />
    </main>
  );
}

function ImportRun() {
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const open = async (files: File[]) => {
    if (!files.length) return;
    setBusy(true);
    setError(null);
    try {
      const run = await api.importTestRun(files);
      navigate(testRunHref(run.id));
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };

  return (
    <section className="panel">
      <h2>Import a test run</h2>
      <div
        className={`dropzone${dragging ? " dragging" : ""}`}
        role="button"
        tabIndex={0}
        aria-label="Choose test result files"
        onClick={() => input.current?.click()}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          void open(Array.from(e.dataTransfer.files));
        }}
      >
        <p className="dropzone-title">{busy ? "Importing…" : "Drop results here or click to choose"}</p>
        <p className="muted small">
          results/&lt;time&gt;.zip or test_result.xml · optionally the logs/&lt;time&gt; folder as a zip
        </p>
      </div>
      <input ref={input} type="file" multiple hidden onChange={(e) => void open(Array.from(e.target.files ?? []))} />
      {error && <p className="error-text">{error}</p>}
    </section>
  );
}

function RunList({ runs, error }: { runs: TestRunSummary[] | null; error: string | null }) {
  const [base, setBase] = useState("");
  const [newer, setNewer] = useState("");
  if (error) return <section className="panel error-text">{error}</section>;
  if (!runs) return <section className="panel muted">Loading…</section>;
  return (
    <section className="panel">
      <h2>Imported runs</h2>
      {!runs.length ? (
        <p className="muted">No runs yet. Import one on the left.</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Suite</th>
              <th>Device</th>
              <th>Started</th>
              <th className="num">Passed</th>
              <th className="num">Failed</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((r) => (
              <tr key={r.id} className="clickable" onClick={() => navigate(testRunHref(r.id))}>
                <td>
                  <a href={testRunHref(r.id)}>{suiteLabel(r.suite)}</a>
                  <div className="muted small">{r.command_line}</div>
                </td>
                <td>{r.device || r.devices}</td>
                <td className="small">{r.start}</td>
                <td className="num">{formatNumber(r.summary.pass ?? 0)}</td>
                <td className={`num${r.summary.failed ? " up" : ""}`}>{formatNumber(r.summary.failed ?? 0)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {runs.length >= 2 && (
        <form
          className="compare-form row"
          onSubmit={(e) => {
            e.preventDefault();
            if (base && newer && base !== newer) navigate(testCompareHref(base, newer));
          }}
        >
          <strong>Compare two runs</strong>
          {(
            [
              ["Base", base, setBase],
              ["New", newer, setNewer],
            ] as const
          ).map(([label, value, set]) => (
            <label key={label}>
              {label}{" "}
              <select value={value} onChange={(e) => set(e.target.value)} aria-label={`${label} run`}>
                <option value="">choose…</option>
                {runs.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.id} · {suiteLabel(r.suite)}
                  </option>
                ))}
              </select>
            </label>
          ))}
          <button type="submit" disabled={!base || !newer || base === newer}>
            Compare
          </button>
        </form>
      )}
    </section>
  );
}

// -- Learn ---------------------------------------------------------------------------------------

export function Learn() {
  const [data, setData] = useState<LearnContent | null>(null);
  useEffect(() => {
    api
      .learn()
      .then(setData)
      .catch(() => setData(null));
  }, []);
  if (!data) return null;
  return (
    <section className="panel learn">
      <h2>Learn: Google test suites</h2>
      <details open>
        <summary>What the suites are</summary>
        <table className="table">
          <thead>
            <tr>
              <th>Suite</th>
              <th>What it checks</th>
              <th>Where to get it</th>
            </tr>
          </thead>
          <tbody>
            {data.suites.map((s) => (
              <tr key={s.name}>
                <td>
                  <strong>{s.name}</strong>
                  <div className="muted small">{s.full}</div>
                </td>
                <td>{s.what}</td>
                <td className="small">{s.where}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
      <details>
        <summary>How a run works (Trade Federation)</summary>
        <ol>
          {data.run_steps.map((s) => (
            <li key={s.step}>
              <strong>{s.step}</strong>: {s.detail}
            </li>
          ))}
        </ol>
        <p className="muted small">{data.host}</p>
      </details>
      <details>
        <summary>Result statuses</summary>
        <ul>
          {data.statuses.map((s) => (
            <li key={s.status}>
              <code>{s.status}</code>: {s.meaning}
            </li>
          ))}
        </ul>
      </details>
      <details>
        <summary>How to read a result</summary>
        <ul>
          {data.reading.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
      </details>
      <details>
        <summary>Console commands</summary>
        <table className="table">
          <tbody>
            {data.commands.map((c) => (
              <tr key={c.command}>
                <td className="mono">{c.command}</td>
                <td>{c.meaning}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
      <details>
        <summary>Exercises</summary>
        <ol>
          {data.exercises.map((x) => (
            <li key={x.title}>
              <strong>{x.title}</strong>: {x.detail}
            </li>
          ))}
        </ol>
      </details>
    </section>
  );
}

// -- One run -------------------------------------------------------------------------------------

export function TestRunView({ id }: { id: string }) {
  const [data, setData] = useState<TestRunDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [failedOnly, setFailedOnly] = useState(true);

  useEffect(() => {
    let timer: number | undefined;
    const load = () =>
      api
        .testRun(id)
        .then((d) => {
          setData(d);
          if (d.logs_state === "analyzing") timer = window.setTimeout(load, 1500);
        })
        .catch((e: unknown) => setError(errorText(e)));
    void load();
    return () => window.clearTimeout(timer);
  }, [id]);

  const modules = useMemo(() => {
    if (!data) return [];
    const list = failedOnly ? data.run.modules.filter((m) => m.failed || !m.done) : data.run.modules;
    return [...list].sort((a, b) => Number(a.done) - Number(b.done) || b.failed - a.failed || a.name.localeCompare(b.name));
  }, [data, failedOnly]);

  if (error) return <div className="notice error">{error}</div>;
  if (!data) return <p className="muted">Loading…</p>;
  const { run } = data;
  const b = run.build;

  return (
    <main className="testrun">
      <p>
        <a href={TESTLAB_HREF}>← Test Lab</a>
      </p>
      <h1>
        {suiteLabel(run.suite)} <span className="muted small">plan {run.suite.plan ?? "?"}</span>
      </h1>
      <table className="table kv">
        <tbody>
          <tr>
            <td>Result</td>
            <td>
              <Counts summary={run.summary} /> · modules done {run.summary.modules_done ?? 0}/
              {run.summary.modules_total ?? 0}
            </td>
          </tr>
          <tr>
            <td>Device</td>
            <td>
              {b.build_model ?? data.devices} · {b.build_type ?? "?"} · Android {b.build_version_release ?? "?"}
              <div className="muted small mono tl-fp">{b.build_fingerprint}</div>
            </td>
          </tr>
          <tr>
            <td>Command</td>
            <td className="mono">{run.attributes.command_line_args}</td>
          </tr>
          <tr>
            <td>Time</td>
            <td>
              {run.attributes.start_display} → {run.attributes.end_display}
            </td>
          </tr>
          {data.retry_of && (
            <tr>
              <td>Retry of</td>
              <td>
                <a href={testRunHref(data.retry_of)}>{data.retry_of}</a> ·{" "}
                <a href={testCompareHref(data.retry_of, data.id)}>compare with it</a> (fixed = flaky)
              </td>
            </tr>
          )}
          <tr>
            <td>Logs of failures</td>
            <td>
              {data.session_id ? (
                <>
                  {data.logs_state === "analyzing" ? "analyzing… " : ""}
                  <a href={sessionHref(data.session_id, "findings")}>open in the log analyzer</a>
                </>
              ) : (
                <span className="muted">not imported (add the logs folder as a zip when importing)</span>
              )}
            </td>
          </tr>
        </tbody>
      </table>
      {b.build_type && b.build_type !== "user" && (
        <p className="notice">
          Build type <code>{b.build_type}</code>: not a certification result (CTS expects a <code>user</code> build).
        </p>
      )}

      <div className="row space-between">
        <h2>Modules</h2>
        <label className="small">
          <input type="checkbox" checked={failedOnly} onChange={(e) => setFailedOnly(e.target.checked)} /> only with
          failures or not finished
        </label>
      </div>
      {modules.length ? (
        <table className="table">
          <thead>
            <tr>
              <th>Module</th>
              <th>ABI</th>
              <th className="num">Passed</th>
              <th className="num">Failed</th>
              <th>Finished</th>
              <th className="num">Time</th>
            </tr>
          </thead>
          <tbody>
            {modules.map((m) => (
              <tr key={`${m.abi} ${m.name}`} className={m.failed || !m.done ? "warn" : ""}>
                <td>{m.name}</td>
                <td>{m.abi}</td>
                <td className="num">
                  {m.passed}/{m.total}
                </td>
                <td className="num">{m.failed}</td>
                <td>
                  {m.done ? "yes" : <span className="tl-fail">no</span>}
                  {m.reason && <div className="muted small">{m.reason.message}</div>}
                </td>
                <td className="num">{Math.round(m.runtime_ms / 1000)} s</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div className="empty">Every module finished without failures.</div>
      )}

      <div className="row space-between">
        <h2>Failures ({run.failures.length})</h2>
        {run.failures.length > 0 && <RetryButton runId={data.id} />}
      </div>
      {run.failures.length ? (
        run.failures.map((f) => <FailureCard key={f.key} f={f} sessionId={data.session_id} />)
      ) : (
        <div className="empty">No failed tests.</div>
      )}
    </main>
  );
}

function RetryButton({ runId }: { runId: string }) {
  const [targets, setTargets] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api
      .labHost()
      .then((h) => setTargets(h.ok ? h.targets : []))
      .catch(() => setTargets([]));
  }, []);
  if (!targets.length) return null;
  const retry = async () => {
    try {
      const job = await api.labRetry(runId, targets[0] ?? "");
      navigate(testJobHref(job.id));
    } catch (e) {
      setError(errorText(e));
    }
  };
  return (
    <span>
      <button type="button" onClick={() => void retry()} title="Run only the failed tests again">
        Retry failed tests on {targets[0]}
      </button>
      {error && <span className="error-text small"> {error}</span>}
    </span>
  );
}

function FailureCard({ f, sessionId }: { f: TestFailure; sessionId: string | null }) {
  return (
    <details className="panel tl-failure">
      <summary>
        <span className="tl-fail">{f.status}</span> <strong>{f.test}</strong>{" "}
        <span className="muted small">
          {f.test_case} · {f.module} {f.abi}
        </span>
        {f.findings.length > 0 && <span className="badge">{f.findings.length} log findings</span>}
        {f.message && <div className="small tl-message">{f.message}</div>}
      </summary>
      {f.findings.length > 0 && (
        <>
          <h3>From the logs at the moment of the failure</h3>
          <ul className="tl-findings">
            {f.findings.map((x) => (
              <li key={x.id}>
                <span className={`sev sev-${x.severity}`}>{x.severity}</span>{" "}
                {sessionId ? <a href={sessionHref(sessionId, "findings")}>{x.title}</a> : x.title}{" "}
                <span className="muted small">{x.rule_id}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      {f.stack && <pre className="tl-stack">{f.stack}</pre>}
      {f.logs.length > 0 && (
        <p className="muted small">
          Logs recorded by Tradefed:{" "}
          {f.logs.map((l) => `${l.kind}${l.stored ? "" : " (not imported)"}`).join(", ")}
        </p>
      )}
    </details>
  );
}

// -- Comparison ----------------------------------------------------------------------------------

const CHANGES: TestChange[] = ["new_failure", "fixed", "still_failing", "new_test", "removed"];

export function TestCompareView({ base, newer }: { base: string; newer: string }) {
  const [data, setData] = useState<TestCompareData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState<Set<TestChange>>(() => new Set(["new_failure", "fixed", "still_failing"]));

  useEffect(() => {
    api
      .compareTestRuns(base, newer)
      .then(setData)
      .catch((e: unknown) => setError(errorText(e)));
  }, [base, newer]);

  if (error) return <div className="notice error">Comparison failed: {error}</div>;
  if (!data) return <p className="muted">Comparing…</p>;
  const rows = data.rows.filter((r) => shown.has(r.change));
  const toggle = (c: TestChange) =>
    setShown((prev) => {
      const next = new Set(prev);
      if (next.has(c)) next.delete(c);
      else next.add(c);
      return next;
    });

  return (
    <main className="compare">
      <p>
        <a href={TESTLAB_HREF}>← Test Lab</a>
      </p>
      <h1>Test run comparison</h1>
      <table className="table">
        <thead>
          <tr>
            <th />
            <th>
              Base · <a href={testRunHref(base)}>{base}</a>
            </th>
            <th>
              New · <a href={testRunHref(newer)}>{newer}</a>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>Suite</td>
            <td>{suiteLabel(data.base.suite)}</td>
            <td>{suiteLabel(data.new.suite)}</td>
          </tr>
          <tr>
            <td>Build</td>
            <td className="small mono tl-fp">{data.base.build.build_fingerprint}</td>
            <td className="small mono tl-fp">{data.new.build.build_fingerprint}</td>
          </tr>
          <tr>
            <td>Result</td>
            <td>
              <Counts summary={data.base.summary} />
            </td>
            <td>
              <Counts summary={data.new.summary} />
            </td>
          </tr>
        </tbody>
      </table>
      <div className="sevbar">
        {CHANGES.map((c) => (
          <button
            key={c}
            type="button"
            className={`st tl-${c}${shown.has(c) ? "" : " off"}`}
            aria-pressed={shown.has(c)}
            onClick={() => toggle(c)}
          >
            {c.replace("_", " ")}: {data.summary[c] ?? 0}
          </button>
        ))}
      </div>
      {rows.length ? (
        <table className="table">
          <thead>
            <tr>
              <th>Change</th>
              <th>Module</th>
              <th>Test</th>
              <th>Base</th>
              <th>New</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.abi} ${r.module} ${r.test}`}>
                <td>
                  <span className={`st tl-${r.change}`}>{r.change.replace("_", " ")}</span>
                </td>
                <td>
                  {r.module} <span className="muted small">{r.abi}</span>
                </td>
                <td>
                  {r.test}
                  {r.message && <div className="muted small">{r.message}</div>}
                </td>
                <td>{r.base_status ?? "-"}</td>
                <td>{r.new_status ?? "-"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div className="empty">No tests with the selected change.</div>
      )}
    </main>
  );
}
