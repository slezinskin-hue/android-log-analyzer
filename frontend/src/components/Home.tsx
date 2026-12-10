import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Device, type SessionStatus } from "../api";
import { fileName, formatNumber } from "../format";
import { navigate, sessionHref, compareHref } from "../route";

export function Home() {
  return (
    <main className="home">
      <div className="home-grid">
        <FileOpen />
        <LiveDevice />
      </div>
      <RecentSessions />
    </main>
  );
}

function FileOpen() {
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const open = async (files: File[]) => {
    if (!files.length) return;
    setBusy(true);
    setError(null);
    try {
      const session = await api.upload(files);
      navigate(sessionHref(session.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  };

  return (
    <section className="panel">
      <h2>Open log file</h2>
      <div
        className={`dropzone${dragging ? " dragging" : ""}`}
        role="button"
        tabIndex={0}
        aria-label="Choose log files"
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
        <p className="dropzone-title">{busy ? "Uploading and analyzing…" : "Drop logcat files here or click to choose"}</p>
        <p className="muted small">.txt, .log, .gz or .zip · several files (e.g. logcat.0 … logcat.N) are analyzed together</p>
      </div>
      <input
        ref={input}
        type="file"
        multiple
        hidden
        onChange={(e) => void open(Array.from(e.target.files ?? []))}
      />
      {error && <p className="error-text">{error}</p>}
    </section>
  );
}

function LiveDevice() {
  const [devices, setDevices] = useState<Device[]>([]);
  const [adbError, setAdbError] = useState<string | null>(null);
  const [serial, setSerial] = useState<string>("");
  const [address, setAddress] = useState("");
  const [services, setServices] = useState("meminfo, cpuinfo");
  const [intervalS, setIntervalS] = useState(60);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const res = await api.devices();
      setDevices(res.devices);
      setAdbError(res.error);
      setSerial((current) => {
        if (res.devices.some((d) => d.serial === current && d.ready)) return current;
        const ready = res.devices.filter((d) => d.ready);
        return ready.length === 1 && ready[0] ? ready[0].serial : "";
      });
    } catch (e) {
      setAdbError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const connect = async () => {
    setError(null);
    setMessage(null);
    try {
      setMessage((await api.connect(address)).message);
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      const list = services
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const session = await api.startLive(serial, list, intervalS);
      navigate(sessionHref(session.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  };

  return (
    <section className="panel">
      <h2>Live device</h2>
      <p className="muted small">
        Read-only: the tool only reads logcat, dumpsys and getprop. It never clears logs or changes the
        device.
      </p>
      <div className="row space-between">
        <strong>Devices</strong>
        <button type="button" className="link" onClick={() => void refresh()}>
          Refresh
        </button>
      </div>
      {adbError && <p className="error-text">{adbError}</p>}
      {devices.length === 0 && !adbError && (
        <p className="muted">No devices. Connect one over USB (USB debugging on) or over Wi-Fi below.</p>
      )}
      <ul className="device-list">
        {devices.map((d) => (
          <li key={d.serial}>
            <label className={d.ready ? "" : "disabled"}>
              <input
                type="radio"
                name="device"
                value={d.serial}
                disabled={!d.ready}
                checked={serial === d.serial}
                onChange={() => setSerial(d.serial)}
              />
              <span className="device-name">{d.model ?? d.serial}</span>
              <span className="muted small">
                {d.serial} · {d.transport}
                {!d.ready && ` · ${d.state}`}
              </span>
            </label>
          </li>
        ))}
      </ul>
      <div className="row">
        <input
          className="grow"
          placeholder="Wi-Fi: IP address[:port]"
          value={address}
          onChange={(e) => setAddress(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && address && void connect()}
        />
        <button type="button" disabled={!address} onClick={() => void connect()}>
          Connect
        </button>
      </div>
      {message && <p className="muted small">{message}</p>}
      <div className="row">
        <label className="grow">
          <span className="small muted">dumpsys snapshots</span>
          <input value={services} onChange={(e) => setServices(e.target.value)} />
        </label>
        <label>
          <span className="small muted">every</span>
          <select value={intervalS} onChange={(e) => setIntervalS(Number(e.target.value))}>
            {[30, 60, 120, 300, 600].map((s) => (
              <option key={s} value={s}>
                {s < 60 ? `${s} s` : `${s / 60} min`}
              </option>
            ))}
          </select>
        </label>
      </div>
      <button type="button" className="primary" disabled={!serial || busy} onClick={() => void start()}>
        {busy ? "Starting…" : "Start live analysis"}
      </button>
      {error && <p className="error-text">{error}</p>}
    </section>
  );
}

function RecentSessions() {
  const [sessions, setSessions] = useState<SessionStatus[] | null>(null);
  useEffect(() => {
    api
      .sessions()
      .then(setSessions)
      .catch(() => setSessions([]));
  }, []);
  if (!sessions?.length) return null;
  return (
    <section className="panel">
      <h2>Recent sessions</h2>
      <table className="table">
        <thead>
          <tr>
            <th>Session</th>
            <th>Source</th>
            <th>State</th>
            <th className="num">Lines</th>
            <th className="num">Findings</th>
          </tr>
        </thead>
        <tbody>
          {sessions.slice(0, 20).map((s) => (
            <tr key={s.id} className="clickable" onClick={() => navigate(sessionHref(s.id))}>
              <td>
                <a href={sessionHref(s.id)}>{s.id}</a>
              </td>
              <td>{s.kind === "live" ? `${s.device?.model ?? ""} ${s.serial ?? ""}` : (s.files ?? []).map(fileName).join(", ")}</td>
              <td>
                <span className={`state state-${s.state}`}>{s.state}</span>
              </td>
              <td className="num">{formatNumber(s.lines)}</td>
              <td className="num">{s.findings}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <CompareForm sessions={sessions} />
    </section>
  );
}

const FINISHED = ["ready", "stopped"];

function CompareForm({ sessions }: { sessions: SessionStatus[] }) {
  const done = sessions.filter((s) => FINISHED.includes(s.state));
  const [base, setBase] = useState("");
  const [newer, setNewer] = useState("");
  if (done.length < 2) return null;
  const label = (s: SessionStatus) =>
    `${s.id} · ${s.kind === "live" ? (s.device?.model ?? s.serial ?? "live") : (s.files ?? []).map(fileName).join(", ")}`;
  return (
    <form
      className="compare-form row"
      onSubmit={(e) => {
        e.preventDefault();
        if (base && newer && base !== newer) navigate(compareHref(base, newer));
      }}
    >
      <strong>Compare two sessions</strong>
      <label>
        Base{" "}
        <select value={base} onChange={(e) => setBase(e.target.value)} aria-label="Base session">
          <option value="">choose…</option>
          {done.map((s) => (
            <option key={s.id} value={s.id}>
              {label(s)}
            </option>
          ))}
        </select>
      </label>
      <label>
        New{" "}
        <select value={newer} onChange={(e) => setNewer(e.target.value)} aria-label="New session">
          <option value="">choose…</option>
          {done.map((s) => (
            <option key={s.id} value={s.id}>
              {label(s)}
            </option>
          ))}
        </select>
      </label>
      <button type="submit" disabled={!base || !newer || base === newer}>
        Compare
      </button>
    </form>
  );
}
