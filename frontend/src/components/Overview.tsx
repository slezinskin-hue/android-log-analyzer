import { useEffect, useState } from "react";
import { api, SEVERITIES, type HealthScore, type RateBucket, type Report, type SessionStatus, type Trends } from "../api";
import { fileName, formatKb, formatNumber } from "../format";
import { MultiLineChart } from "./Charts";

interface Props {
  id: string;
  status: SessionStatus;
  report: Report | null;
}

export function Overview({ id, status, report }: Props) {
  const device = report?.session.device ?? status.device;
  return (
    <section className="overview">
      {report && (
        <div className="cards">
          <Card label="Log entries" value={formatNumber(report.session.entries)} />
          <Card label="From" value={report.session.start_ts} />
          <Card label="To" value={report.session.end_ts} />
          <Card label="Duration" value={report.session.duration ?? "-"} />
          <Card label="Boots" value={String(report.session.boots)} />
          <Card label="Findings" value={String(report.summary.findings)} />
          {report.health && <HealthCard health={report.health} />}
        </div>
      )}
      {report && (
        <div className="sevbar">
          {SEVERITIES.map((s) => (
            <span key={s} className={`sev sev-${s}`}>
              {s}: {report.summary.by_severity[s] ?? 0}
            </span>
          ))}
        </div>
      )}
      {device && (device.model || device.build_fingerprint) && (
        <p className="muted small">
          {[device.manufacturer, device.model, device.android_version && `Android ${device.android_version}`]
            .filter(Boolean)
            .join(" · ")}
          {device.timezone && ` · device time zone ${device.timezone}`}
          {device.kernel_version && (
            <>
              <br />
              Kernel: {device.kernel_version}
            </>
          )}
          {device.build_fingerprint && (
            <>
              <br />
              Build: {device.build_fingerprint}
            </>
          )}
        </p>
      )}
      {status.kind === "live" && <LiveInfo status={status} />}

      <h3>Lines per minute</h3>
      <RateChart id={id} refreshKey={`${status.version}:${Math.floor(status.lines / 2000)}`} />
      <TrendsPanel id={id} refreshKey={`${status.version}:${status.sections ?? status.snapshots ?? 0}`} />

      {report && (
        <div className="grid2">
          <CountTable title="Top tags" rows={report.stats.top_tags} />
          <CountTable title="Top error tags (E/F)" rows={report.stats.top_error_tags} />
          <CountTable title="Chattiest processes" rows={report.stats.top_processes} />
          <CountTable
            title="Levels"
            rows={Object.entries(report.stats.levels).map(([k, v]) => [k, v] as [string, number])}
          />
        </div>
      )}

      {report && report.boots.length > 0 && (
        <>
          <h3>Boots</h3>
          <table className="table">
            <thead>
              <tr>
                <th>#</th>
                <th>From</th>
                <th>To</th>
                <th className="num">Entries</th>
                <th>Boot in log</th>
                <th className="num">Screen on after</th>
              </tr>
            </thead>
            <tbody>
              {report.boots.map((b) => (
                <tr key={b.boot_id}>
                  <td>{b.boot_id}</td>
                  <td>{b.start_ts}</td>
                  <td>{b.end_ts}</td>
                  <td className="num">{formatNumber(b.entries)}</td>
                  <td>{b.started_in_log ? "yes" : "no (log starts mid-run)"}</td>
                  <td className="num">{b.enable_screen_ms === null ? "-" : `${(b.enable_screen_ms / 1000).toFixed(1)} s`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}

      {report && (
        <>
          <h3>Inputs</h3>
          <table className="table">
            <thead>
              <tr>
                <th>File</th>
                <th>Format</th>
                <th>Encoding</th>
                <th className="num">Parsed</th>
                <th className="num">Skipped</th>
                <th>Notes</th>
              </tr>
            </thead>
            <tbody>
              {report.inputs.map((i) => (
                <tr key={i.path}>
                  <td title={i.path}>{fileName(i.path)}</td>
                  <td>{i.format ?? i.kind ?? "?"}</td>
                  <td>{i.encoding ?? "-"}</td>
                  <td className="num">{formatNumber(i.lines_parsed)}</td>
                  <td className="num">{formatNumber(i.lines_skipped)}</td>
                  <td>{i.note ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}

function TrendsPanel({ id, refreshKey }: { id: string; refreshKey: string }) {
  const [trends, setTrends] = useState<Trends | null>(null);
  useEffect(() => {
    api
      .trends(id)
      .then(setTrends)
      .catch(() => setTrends(null));
  }, [id, refreshKey]);
  if (!trends) return null;
  const mem = trends.memory;
  const cpu = trends.cpu;

  const cpuSeries = [{ name: "Total", values: cpu.total_pct }, ...cpu.processes];
  return (
    <>
      {mem.times.length >= 2 && (
        <>
          <h3>Free RAM over time{mem.total_ram_kb ? ` (of ${formatKb(mem.total_ram_kb)})` : ""}</h3>
          <MultiLineChart
            title="Free RAM over time"
            labels={mem.times}
            series={[{ name: "Free RAM", values: mem.free_ram_kb }]}
            format={(v) => formatKb(v)}
            height={100}
          />
          <h3>Biggest processes over time ({(mem.metric ?? "pss").toUpperCase()}, from meminfo snapshots)</h3>
          <MultiLineChart
            title="Process memory over time"
            labels={mem.times}
            series={mem.processes}
            format={(v) => formatKb(v)}
          />
        </>
      )}
      {cpu.times.length >= 2 && (
        <>
          <h3>CPU over time (from cpuinfo snapshots)</h3>
          <MultiLineChart title="CPU over time" labels={cpu.times} series={cpuSeries} format={(v) => `${v.toFixed(0)}%`} />
        </>
      )}
    </>
  );
}

function LiveInfo({ status }: { status: SessionStatus }) {
  return (
    <div className="notice">
      <strong>{status.state}</strong> · {formatNumber(status.lines)} lines recorded
      {status.dumpsys_services?.length
        ? ` · dumpsys ${status.dumpsys_services.join(", ")} every ${status.dumpsys_interval_s ?? "?"} s (${status.snapshots ?? 0} snapshots)`
        : " · no dumpsys snapshots"}
      {status.gaps?.length ? ` · ${status.gaps.length} reconnect(s)` : ""}
      {status.directory && (
        <div className="small muted">Recording: {status.directory}</div>
      )}
    </div>
  );
}

function HealthCard({ health }: { health: HealthScore }) {
  const worst = Object.entries(health.by_category)
    .slice(0, 3)
    .map(([category, points]) => `${category} −${points}`)
    .join(", ");
  return (
    <div className="card" title={worst ? `Most points lost: ${worst}` : "No findings cost points"}>
      <div className="label">Health score</div>
      <div className={`value health-${health.grade}`}>
        {health.score}/100 <span className="muted small">{health.grade}</span>
      </div>
    </div>
  );
}

function Card({ label, value }: { label: string; value: string }) {
  return (
    <div className="card">
      <div className="label">{label}</div>
      <div className="value">{value}</div>
    </div>
  );
}

function CountTable({ title, rows }: { title: string; rows: [string, number][] }) {
  return (
    <table className="table">
      <thead>
        <tr>
          <th>{title}</th>
          <th className="num">Lines</th>
        </tr>
      </thead>
      <tbody>
        {rows.length ? (
          rows.map(([name, n]) => (
            <tr key={name}>
              <td>{name}</td>
              <td className="num">{formatNumber(n)}</td>
            </tr>
          ))
        ) : (
          <tr>
            <td colSpan={2} className="muted">
              none
            </td>
          </tr>
        )}
      </tbody>
    </table>
  );
}

const W = 900;
const H = 140;

export function RateChart({ id, refreshKey }: { id: string; refreshKey: string }) {
  const [buckets, setBuckets] = useState<RateBucket[] | null>(null);
  useEffect(() => {
    api
      .rate(id)
      .then(setBuckets)
      .catch(() => setBuckets([]));
  }, [id, refreshKey]);

  if (!buckets) return <p className="muted small">Loading…</p>;
  if (buckets.length < 2) return <p className="muted small">Not enough timestamped data for a chart yet.</p>;
  const peak = Math.max(...buckets.map((b) => b.total), 1);
  const step = W / (buckets.length - 1);
  const pts = (key: "total" | "errors") =>
    buckets.map((b, i) => `${(i * step).toFixed(1)},${(H - (b[key] / peak) * (H - 4)).toFixed(1)}`).join(" ");
  return (
    <>
      <svg className="chart" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label="Log lines per minute">
        <polyline fill="none" stroke="var(--accent)" strokeWidth="1.5" points={pts("total")} />
        <polyline fill="none" stroke="var(--err-line)" strokeWidth="1.5" points={pts("errors")} />
      </svg>
      <div className="legend small muted">
        <b className="total">—</b> all lines · <b className="errors">—</b> errors (E/F) · peak {formatNumber(peak)} lines/min ·{" "}
        {buckets.length} minutes with entries (gaps not to scale)
      </div>
    </>
  );
}
