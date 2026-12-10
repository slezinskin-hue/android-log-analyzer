import { useEffect, useMemo, useState } from "react";
import { api, SEVERITIES, type Evidence, type FindingData, type LogRow, type Severity } from "../api";
import { levelChar } from "../format";

interface Props {
  id: string;
  findings: FindingData[];
  onShowInLog: (ev: Evidence) => void;
}

export function Findings({ id, findings, onShowInLog }: Props) {
  const [shown, setShown] = useState<Set<Severity>>(() => new Set(SEVERITIES));
  const [text, setText] = useState("");

  const counts = useMemo(() => {
    const c: Partial<Record<Severity, number>> = {};
    for (const f of findings) c[f.severity] = (c[f.severity] ?? 0) + 1;
    return c;
  }, [findings]);

  const needle = text.trim().toLowerCase();
  const visible = findings.filter(
    (f) =>
      shown.has(f.severity) &&
      (!needle || `${f.title} ${f.category} ${f.process ?? ""} ${f.rule_id}`.toLowerCase().includes(needle)),
  );

  const toggle = (s: Severity) =>
    setShown((prev) => {
      const next = new Set(prev);
      if (next.has(s)) next.delete(s);
      else next.add(s);
      return next;
    });

  if (!findings.length) return <div className="empty">No problems found.</div>;

  return (
    <section>
      <div className="toolbar">
        {SEVERITIES.map((s) => (
          <button
            key={s}
            type="button"
            className={`sev sev-${s}${shown.has(s) ? "" : " off"}`}
            onClick={() => toggle(s)}
            aria-pressed={shown.has(s)}
          >
            {s}: {counts[s] ?? 0}
          </button>
        ))}
        <input
          className="grow"
          placeholder="Filter findings (title, category, process, rule)"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      </div>
      {visible.map((f, i) => (
        <FindingCard
          key={f.id}
          id={id}
          finding={f}
          defaultOpen={i < 3 && (f.severity === "critical" || f.severity === "high")}
          onShowInLog={onShowInLog}
        />
      ))}
      {!visible.length && <div className="empty">No findings match the filter.</div>}
    </section>
  );
}

function FindingCard({
  id,
  finding: f,
  defaultOpen,
  onShowInLog,
}: {
  id: string;
  finding: FindingData;
  defaultOpen: boolean;
  onShowInLog: (ev: Evidence) => void;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const [lines, setLines] = useState<LogRow[][] | null>(null);

  useEffect(() => {
    if (!open || lines) return;
    Promise.all(f.evidence.slice(0, 3).map((ev) => api.lines(id, ev).then((r) => r.rows)))
      .then(setLines)
      .catch(() => setLines([]));
  }, [open, lines, id, f.evidence]);

  const first = f.evidence[0];
  return (
    <article className={`finding${open ? " open" : ""}`}>
      <button type="button" className="finding-head" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className={`sev sev-${f.severity}`}>{f.severity}</span>
        <span className="finding-title">{f.title}</span>
        <span className="muted small">
          {f.category}
          {f.count > 1 && <strong> · {f.count}×</strong>}
          {f.first_ts && ` · ${f.first_ts}`}
        </span>
      </button>
      {open && (
        <div className="finding-body">
          {f.description && <pre className="desc">{f.description}</pre>}
          {f.hint && <div className="hint">{f.hint}</div>}
          {lines === null && f.evidence.length > 0 && <p className="muted small">Loading log lines…</p>}
          {lines?.map((rows, i) => (
            <pre key={i} className="evidence">
              {rows.map((r) => (
                <div key={r.id} className={`lvl-${levelChar(r.level)}`}>
                  <span className="ln">{r.line_no}</span> {r.ts_raw} {levelChar(r.level)} {r.tag}: {r.message}
                </div>
              ))}
            </pre>
          ))}
          <div className="row small muted">
            <span>
              Rule {f.rule_id}
              {f.process && ` · process ${f.process}`}
              {f.last_ts && f.last_ts !== f.first_ts && ` · last seen ${f.last_ts}`}
            </span>
            {first && (
              <button type="button" className="link" onClick={() => onShowInLog(first)}>
                Show in log
              </button>
            )}
          </div>
        </div>
      )}
    </article>
  );
}
