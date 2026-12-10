import { useMemo, useState } from "react";
import type { FindingData, TimelineEvent } from "../api";

const LANE_ORDER = [
  "boot",
  "system",
  "crash",
  "process",
  "memory",
  "power",
  "car",
  "bluetooth",
  "audio",
  "network",
  "thermal",
];
const LANE_LABELS: Record<string, string> = {
  boot: "Boot & clock",
  system: "System",
  crash: "Crashes & ANRs",
  process: "Processes",
  memory: "Memory",
  power: "Power",
  car: "Car",
  bluetooth: "Bluetooth",
  audio: "Audio",
  network: "Network",
  thermal: "Thermal",
};
const W = 900;
const ROW = 22;
const MAX_REAL_SPAN_NS = 2 * 24 * 3600 * 1e9; // beyond this (clock jumps) positions use order

interface Props {
  events: TimelineEvent[];
  findings: FindingData[];
  onShowFinding: (findingId: string) => void;
}

export function TimelineView({ events, findings, onShowFinding }: Props) {
  const lanes = useMemo(() => {
    const present = Array.from(new Set(events.map((e) => e.lane)));
    return [...LANE_ORDER.filter((l) => present.includes(l)), ...present.filter((l) => !LANE_ORDER.includes(l))];
  }, [events]);
  const [hidden, setHidden] = useState<Set<string>>(() => new Set());
  const severity = useMemo(() => new Map(findings.map((f) => [f.id, f.severity])), [findings]);

  if (!events.length) return <div className="empty">No timed events in this session.</div>;

  const shown = events.filter((e) => !hidden.has(e.lane));
  const first = events[0]?.ts_ns ?? 0;
  const last = events[events.length - 1]?.ts_ns ?? first;
  const byTime = last - first > 0 && last - first <= MAX_REAL_SPAN_NS;
  const x = (e: TimelineEvent, i: number) =>
    byTime ? ((e.ts_ns - first) / (last - first)) * (W - 10) + 5 : (i / Math.max(events.length - 1, 1)) * (W - 10) + 5;
  const visibleLanes = lanes.filter((l) => !hidden.has(l));

  const toggle = (lane: string) =>
    setHidden((prev) => {
      const next = new Set(prev);
      if (next.has(lane)) next.delete(lane);
      else next.add(lane);
      return next;
    });

  return (
    <section>
      <div className="toolbar">
        {lanes.map((lane) => (
          <button
            key={lane}
            type="button"
            className={`lane-chip lane-${lane}${hidden.has(lane) ? " off" : ""}`}
            aria-pressed={!hidden.has(lane)}
            onClick={() => toggle(lane)}
          >
            {LANE_LABELS[lane] ?? lane}: {events.filter((e) => e.lane === lane).length}
          </button>
        ))}
      </div>
      <svg
        className="chart timeline-strip"
        viewBox={`0 0 ${W} ${Math.max(visibleLanes.length, 1) * ROW + 6}`}
        role="img"
        aria-label="Events over time"
      >
        {visibleLanes.map((lane, li) => (
          <line key={lane} x1="0" x2={W} y1={li * ROW + ROW / 2 + 3} y2={li * ROW + ROW / 2 + 3} className="lane-line" />
        ))}
        {events.map((e, i) =>
          hidden.has(e.lane) ? null : (
            <circle
              key={i}
              cx={x(e, i)}
              cy={visibleLanes.indexOf(e.lane) * ROW + ROW / 2 + 3}
              r={e.finding_id && ["critical", "high"].includes(severity.get(e.finding_id) ?? "") ? 6 : 4}
              className={`lane-dot lane-${e.lane}`}
              onClick={() => e.finding_id && onShowFinding(e.finding_id)}
            >
              <title>
                {e.ts} · {e.label}
              </title>
            </circle>
          ),
        )}
      </svg>
      <p className="muted small">
        {events[0]?.ts} → {events[events.length - 1]?.ts}
        {!byTime && " · positions follow the order of events (the clock jumped, so the time scale is not used)"}
      </p>
      <table className="table">
        <thead>
          <tr>
            <th>Time</th>
            <th>Lane</th>
            <th>Event</th>
          </tr>
        </thead>
        <tbody>
          {shown.slice(0, 1000).map((e, i) => (
            <tr key={i} className={e.finding_id ? "clickable" : ""} onClick={() => e.finding_id && onShowFinding(e.finding_id)}>
              <td className="mono small">{e.ts}</td>
              <td>
                <span className={`lane-chip lane-${e.lane}`}>{LANE_LABELS[e.lane] ?? e.lane}</span>
              </td>
              <td>
                {e.label}
                {e.finding_id && severity.get(e.finding_id) && (
                  <span className={`sev sev-${severity.get(e.finding_id)}`} style={{ marginLeft: 8 }}>
                    {severity.get(e.finding_id)}
                  </span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {shown.length > 1000 && <p className="muted small">Showing 1000 of {shown.length} events.</p>}
    </section>
  );
}
