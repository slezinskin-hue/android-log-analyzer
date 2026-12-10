import { useEffect, useMemo, useRef, useState } from "react";
import { api, SEVERITIES, type Evidence, type FindingData, type LogRow, type Severity } from "../api";
import { levelChar } from "../format";

interface Props {
  id: string;
  findings: FindingData[];
  onShowInLog: (ev: Evidence) => void;
  focus?: { id: string; nonce: number } | null;
  onFocus?: (findingId: string) => void;
}

export function Findings({ id, findings, onShowInLog, focus = null, onFocus }: Props) {
  const [shown, setShown] = useState<Set<Severity>>(() => new Set(SEVERITIES));
  const [text, setText] = useState("");
  const [hideKnown, setHideKnown] = useState(false);
  // changes made here since the report was loaded: finding id -> reason (null = not known)
  const [knownOverride, setKnownOverride] = useState<Map<string, string | null>>(() => new Map());
  const knownOf = (f: FindingData) => (knownOverride.has(f.id) ? knownOverride.get(f.id) : f.known) ?? null;
  const setKnown = (findingId: string, reason: string | null) =>
    setKnownOverride((prev) => new Map(prev).set(findingId, reason));

  const counts = useMemo(() => {
    const c: Partial<Record<Severity, number>> = {};
    for (const f of findings) c[f.severity] = (c[f.severity] ?? 0) + 1;
    return c;
  }, [findings]);

  const titles = useMemo(() => new Map(findings.map((f) => [f.id, f.title])), [findings]);
  const needle = text.trim().toLowerCase();
  const knownCount = findings.filter((f) => knownOf(f)).length;
  const visible = findings.filter(
    (f) =>
      shown.has(f.severity) &&
      !(hideKnown && knownOf(f)) &&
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
        {knownCount > 0 && (
          <label className="small">
            <input type="checkbox" checked={hideKnown} onChange={(e) => setHideKnown(e.target.checked)} /> Hide known (
            {knownCount})
          </label>
        )}
      </div>
      {visible.map((f, i) => (
        <FindingCard
          key={f.id}
          id={id}
          finding={f}
          defaultOpen={i < 3 && (f.severity === "critical" || f.severity === "high")}
          onShowInLog={onShowInLog}
          focus={focus?.id === f.id ? focus.nonce : null}
          titles={titles}
          onFocus={onFocus}
          known={knownOf(f)}
          onKnownChange={(reason) => setKnown(f.id, reason)}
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
  focus,
  titles,
  onFocus,
  known,
  onKnownChange,
}: {
  id: string;
  finding: FindingData;
  defaultOpen: boolean;
  onShowInLog: (ev: Evidence) => void;
  focus: number | null;
  titles: Map<string, string>;
  onFocus?: (findingId: string) => void;
  known: string | null;
  onKnownChange: (reason: string | null) => void;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const card = useRef<HTMLElement>(null);

  useEffect(() => {
    if (focus === null) return;
    setOpen(true);
    card.current?.scrollIntoView?.({ block: "start", behavior: "smooth" });
  }, [focus]);
  const [lines, setLines] = useState<LogRow[][] | null>(null);

  useEffect(() => {
    if (!open || lines) return;
    Promise.all(f.evidence.slice(0, 3).map((ev) => api.lines(id, ev).then((r) => r.rows)))
      .then(setLines)
      .catch(() => setLines([]));
  }, [open, lines, id, f.evidence]);

  const [copied, setCopied] = useState<string | null>(null);
  const copy = async (format: "jira" | "markdown") => {
    try {
      const text = await api.exportFinding(id, f.id, format);
      await navigator.clipboard.writeText(text);
      setCopied(format === "jira" ? "Copied for Jira" : "Copied as Markdown");
    } catch (e) {
      setCopied(`Copy failed: ${e instanceof Error ? e.message : String(e)}`);
    }
  };

  const toggleKnown = async () => {
    try {
      if (known) {
        await api.unmarkKnown(f);
        onKnownChange(null);
        setCopied("No longer a known problem");
      } else {
        const reason = window.prompt("Why is this a known problem? (e.g. ticket number)", "")?.trim();
        if (!reason) return;
        await api.markKnown(f.id, reason);
        onKnownChange(reason);
        setCopied("Marked as known");
      }
    } catch (e) {
      setCopied(`Failed: ${e instanceof Error ? e.message : String(e)}`);
    }
  };

  const first = f.evidence[0];
  return (
    <article ref={card} className={`finding${open ? " open" : ""}${focus !== null ? " focused" : ""}`}>
      <button type="button" className="finding-head" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className={`sev sev-${f.severity}`}>{f.severity}</span>
        {known && (
          <span className="known" title={`Known problem: ${known}`}>
            known
          </span>
        )}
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
          {lines?.filter((rows) => rows.length > 0).map((rows, i) => (
            <pre key={i} className="evidence">
              {rows.map((r) => (
                <div key={r.id} className={`lvl-${levelChar(r.level)}`}>
                  <span className="ln">{r.line_no}</span> {r.ts_raw} {levelChar(r.level)} {r.tag}: {r.message}
                </div>
              ))}
            </pre>
          ))}
          {f.related && f.related.length > 0 && (
            <div className="related small">
              <span className="muted">Related:</span>
              {f.related.map((rid) => (
                <button key={rid} type="button" className="chip-link" onClick={() => onFocus?.(rid)}>
                  {titles.get(rid) ?? rid}
                </button>
              ))}
            </div>
          )}
          <div className="row small muted">
            <span>
              Rule {f.rule_id}
              {f.process && ` · process ${f.process}`}
              {f.last_ts && f.last_ts !== f.first_ts && ` · last seen ${f.last_ts}`}
            </span>
            <span className="actions">
              {copied && <span role="status">{copied}</span>}
              <button
                type="button"
                className="link"
                onClick={() => void copy("jira")}
                title="Jira wiki markup with the log lines"
              >
                Copy for Jira
              </button>
              <button type="button" className="link" onClick={() => void copy("markdown")}>
                Copy as Markdown
              </button>
              <button
                type="button"
                className="link"
                onClick={() => void toggleKnown()}
                title={known ? `Known problem: ${known}` : "Accept for now: it will not fail CI checks"}
              >
                {known ? "Unmark known" : "Mark as known"}
              </button>
              {first && (
                <button type="button" className="link" onClick={() => onShowInLog(first)}>
                  Show in log
                </button>
              )}
            </span>
          </div>
        </div>
      )}
    </article>
  );
}
