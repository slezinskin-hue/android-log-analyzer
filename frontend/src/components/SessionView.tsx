import { useCallback, useEffect, useState } from "react";
import { api, isActive, type Evidence, type Report, type SessionStatus } from "../api";
import { fileName, formatNumber } from "../format";
import { navigate, sessionHref, type Tab } from "../route";
import { DumpsysView } from "./DumpsysView";
import { Findings } from "./Findings";
import { LogView } from "./LogView";
import { Overview } from "./Overview";
import { TimelineView } from "./TimelineView";

export interface Jump extends Evidence {
  nonce: number;
}

const POLL_MS = 1000;

export function SessionView({ id, tab }: { id: string; tab: Tab }) {
  const [status, setStatus] = useState<SessionStatus | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [jump, setJump] = useState<Jump | null>(null);
  const [stopping, setStopping] = useState(false);
  const [focus, setFocus] = useState<{ id: string; nonce: number } | null>(null);

  useEffect(() => {
    api
      .session(id)
      .then((d) => {
        setStatus(d.status);
        setReport(d.report);
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, [id]);

  const active = isActive(status);
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => {
      api
        .status(id)
        .then(setStatus)
        .catch(() => undefined);
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [id, active]);

  const version = status?.version;
  const state = status?.state;
  useEffect(() => {
    if (version === undefined || state === "analyzing" || state === "error") return;
    api
      .session(id)
      .then((d) => setReport(d.report))
      .catch(() => undefined);
  }, [id, version, state]);

  const showInLog = useCallback(
    (ev: Evidence) => {
      setJump({ ...ev, nonce: Date.now() });
      navigate(sessionHref(id, "log"));
    },
    [id],
  );

  const showFinding = useCallback(
    (findingId: string) => {
      setFocus({ id: findingId, nonce: Date.now() });
      navigate(sessionHref(id, "findings"));
    },
    [id],
  );

  const stop = async () => {
    setStopping(true);
    try {
      setStatus(await api.stop(id));
    } finally {
      setStopping(false);
    }
  };

  if (error) {
    return (
      <main>
        <div className="notice error">{error}</div>
        <a href="#/">Back</a>
      </main>
    );
  }
  if (!status) return <main className="muted">Loading…</main>;

  const live = status.kind === "live";
  const title = live
    ? `${status.device?.model ?? "Device"} · ${status.serial ?? ""}`
    : (status.files ?? []).map(fileName).join(", ") || status.id;
  const dumpsysCount = status.sections ?? status.snapshots ?? 0;
  const tabs: Tab[] = ["overview", "findings", "timeline", "log"];
  if (live || dumpsysCount > 0) tabs.push("dumpsys");

  return (
    <main>
      <div className="session-header">
        <div>
          <h1>{title}</h1>
          <div className="muted small">
            {live ? "Live session" : "File analysis"} · {status.id}
          </div>
        </div>
        <div className="session-actions">
          <span className={`state state-${status.state}`}>{status.state}</span>
          <span className="metric">{formatNumber(status.lines)} lines</span>
          {live && status.rate !== undefined && <span className="metric">{status.rate} lines/s</span>}
          <span className="metric">{status.findings} findings</span>
          {live && active && (
            <button type="button" onClick={() => void stop()} disabled={stopping}>
              {stopping ? "Stopping…" : "Stop"}
            </button>
          )}
          {report && (
            <>
              <a className="button" href={api.reportUrl(id)} target="_blank" rel="noreferrer">
                HTML report
              </a>
              <a
                className="button"
                href={api.reportUrl(id, true)}
                target="_blank"
                rel="noreferrer"
                title="MAC and IP addresses, phone numbers, e-mails, IMEI, serial numbers … replaced by pseudonyms"
              >
                Anonymized report
              </a>
            </>
          )}
        </div>
      </div>

      {status.error && <div className="notice error">{status.error}</div>}
      {status.state === "analyzing" && (
        <div className="notice">Analyzing… {formatNumber(status.lines)} lines so far.</div>
      )}

      <nav className="tabs">
        {tabs.map((t) => (
          <a key={t} href={sessionHref(id, t)} className={t === tab ? "active" : ""}>
            {t === "dumpsys" && !live ? "Sections" : TAB_LABELS[t]}
            {t === "findings" && status.findings ? ` (${status.findings})` : ""}
          </a>
        ))}
      </nav>

      {tab === "overview" && <Overview id={id} status={status} report={report} />}
      {tab === "findings" &&
        (report ? (
          <Findings id={id} findings={report.findings} onShowInLog={showInLog} focus={focus} onFocus={showFinding} />
        ) : (
          <p className="muted">Findings appear when the analysis is done.</p>
        ))}
      {tab === "timeline" &&
        (report ? (
          <TimelineView events={report.timeline} findings={report.findings} onShowFinding={showFinding} />
        ) : (
          <p className="muted">The timeline appears when the analysis is done.</p>
        ))}
      {tab === "log" &&
        (status.state === "analyzing" ? (
          <p className="muted">The log is available when the analysis is done.</p>
        ) : (
          <LogView id={id} active={active} lines={status.lines} jump={jump} />
        ))}
      {tab === "dumpsys" && <DumpsysView id={id} count={dumpsysCount} />}
    </main>
  );
}

const TAB_LABELS: Record<Tab, string> = {
  overview: "Overview",
  findings: "Findings",
  timeline: "Timeline",
  log: "Log",
  dumpsys: "dumpsys",
};
