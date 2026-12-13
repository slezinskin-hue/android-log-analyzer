import { useEffect, useState } from "react";
import { api, type HalInfo, type Lesson } from "../api";
import { testRunHref } from "../route";

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export const PRESET_EVENT = "ala-testlab-preset";

/** Fill the run form with a lesson's module (and test). */
function applyPreset(preset: Lesson["preset"]) {
  window.dispatchEvent(new CustomEvent(PRESET_EVENT, { detail: preset }));
  document.getElementById("tl-run-form")?.scrollIntoView({ behavior: "smooth", block: "start" });
}

export function Lessons() {
  const [lessons, setLessons] = useState<Lesson[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .lessons()
      .then(setLessons)
      .catch((e: unknown) => setError(errorText(e)));
  }, []);

  if (error) return <section className="panel error-text">{error}</section>;
  if (!lessons) return null;
  const done = lessons.filter((l) => l.done).length;

  return (
    <section className="panel lessons">
      <div className="row space-between">
        <h2>Lessons</h2>
        <span className="muted small">
          {done}/{lessons.length} done
        </span>
      </div>
      <div className="tl-lessonbar" aria-label={`${done} of ${lessons.length} lessons done`}>
        <div style={{ width: `${Math.round((done / lessons.length) * 100)}%` }} />
      </div>
      {lessons.map((l) => (
        <details key={l.id} className={`tl-lesson${l.done ? " done" : ""}`} open={!l.done && l === lessons.find((x) => !x.done)}>
          <summary>
            <span className={l.done ? "tl-pass" : "muted"}>{l.done ? "✓" : "○"}</span> <strong>{l.title}</strong>{" "}
            <span className="muted small">{l.goal}</span>
          </summary>
          <ol>
            {l.steps.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ol>
          <p className="small">
            <strong>Look for:</strong>
          </p>
          <ul className="small">
            {l.look_for.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ul>
          <div className="row">
            {l.preset.module && (
              <button type="button" onClick={() => applyPreset(l.preset)}>
                Put {l.preset.module}
                {l.preset.test ? " (one test)" : ""} into the run form
              </button>
            )}
            {l.proof_run && (
              <a className="small" href={testRunHref(l.proof_run)}>
                done by run {l.proof_run}
              </a>
            )}
            {!l.auto && (
              <button
                type="button"
                className="link"
                onClick={() => void api.markLesson(l.id, !l.done).then(setLessons)}
              >
                {l.done ? "Mark as not done" : "Mark as done"}
              </button>
            )}
          </div>
        </details>
      ))}
    </section>
  );
}

export function HalExplorer({ devices }: { devices: string[] }) {
  const [serial, setSerial] = useState(devices[0] ?? "");
  const [hals, setHals] = useState<HalInfo[] | null>(null);
  const [carOnly, setCarOnly] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = async () => {
    setBusy(true);
    setError(null);
    try {
      setHals((await api.hals(serial)).hals);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  if (!devices.length) return null;
  const shown = hals ? hals.filter((h) => h.car || !carOnly) : [];

  return (
    <section className="panel">
      <h2>HALs of the device (what VTS would test)</h2>
      <p className="muted small">
        Read-only: <code>service list</code> (AIDL HALs) and <code>lshal</code> (HIDL HALs). VTS runs one test module per
        HAL; the module names below follow AOSP's naming convention. VTS is not published prebuilt, so it does not run
        here.
      </p>
      <div className="row">
        <select value={serial} onChange={(e) => setSerial(e.target.value)} aria-label="Device for HALs">
          {devices.map((d) => (
            <option key={d} value={d}>
              {d}
            </option>
          ))}
        </select>
        <button type="button" disabled={!serial || busy} onClick={() => void load()}>
          {busy ? "Reading…" : "Show HALs"}
        </button>
        <label className="small">
          <input type="checkbox" checked={carOnly} onChange={(e) => setCarOnly(e.target.checked)} /> car HALs only
        </label>
      </div>
      {error && <p className="error-text">{error}</p>}
      {hals && (
        <table className="table">
          <thead>
            <tr>
              <th>Kind</th>
              <th>HAL</th>
              <th>VTS module (by convention)</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((h) => (
              <tr key={h.name}>
                <td>{h.kind.toUpperCase()}</td>
                <td className="mono small">{h.name}</td>
                <td className="mono small">{h.vts_module}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {hals && (
        <p className="muted small">
          {shown.length} of {hals.length} HALs shown.
        </p>
      )}
    </section>
  );
}
