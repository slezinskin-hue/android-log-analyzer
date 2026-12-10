import { useEffect, useMemo, useState } from "react";
import { api, type CompareData, type CompareSide, type CompareStatus } from "../api";
import { formatNumber } from "../format";
import { sessionHref } from "../route";

const STATUSES: CompareStatus[] = ["new", "changed", "gone", "same"];

interface Props {
  base: string;
  newer: string;
}

export function CompareView({ base, newer }: Props) {
  const [data, setData] = useState<CompareData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState<Set<CompareStatus>>(() => new Set(["new", "changed", "gone"]));

  useEffect(() => {
    api
      .compare(base, newer)
      .then(setData)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, [base, newer]);

  const rows = useMemo(() => (data ? data.findings.filter((r) => shown.has(r.status)) : []), [data, shown]);

  if (error) return <div className="notice error">Comparison failed: {error}</div>;
  if (!data) return <p className="muted">Comparing…</p>;

  const toggle = (s: CompareStatus) =>
    setShown((prev) => {
      const next = new Set(prev);
      if (next.has(s)) next.delete(s);
      else next.add(s);
      return next;
    });

  return (
    <section className="compare">
      <div className="row">
        <h1>Comparison</h1>
        <a className="button" href={api.compareUrl(base, newer)} target="_blank" rel="noreferrer">
          HTML comparison
        </a>
      </div>
      <table className="table">
        <thead>
          <tr>
            <th />
            <th>
              Base · <a href={sessionHref(base)}>{base}</a>
            </th>
            <th>
              New · <a href={sessionHref(newer)}>{newer}</a>
            </th>
          </tr>
        </thead>
        <tbody>
          <SideRow label="Inputs" get={(s) => s.inputs.map((p) => p.split(/[\\/]/).pop()).join(", ")} data={data} />
          <SideRow label="Build" get={(s) => s.build ?? "-"} data={data} />
          <SideRow label="Log entries" get={(s) => formatNumber(s.entries)} data={data} />
          <SideRow label="Duration" get={(s) => s.duration ?? "-"} data={data} />
          <SideRow label="Boots (completed)" get={(s) => `${s.boots} (${s.boots_completed})`} data={data} />
          <SideRow
            label="Screen on after boot (median)"
            get={(s) => (s.enable_screen_ms_median !== null ? `${s.enable_screen_ms_median} ms` : "-")}
            data={data}
          />
          <SideRow label="Error lines per 1000" get={(s) => String(s.errors_per_1000)} data={data} />
          <SideRow label="Findings" get={(s) => String(s.findings)} data={data} />
          <tr>
            <td>Health score</td>
            {[data.base, data.new].map((s, i) => (
              <td key={i} className={`health-${s.health.grade}`}>
                {s.health.score}/100 ({s.health.grade})
              </td>
            ))}
          </tr>
        </tbody>
      </table>

      <div className="sevbar">
        {STATUSES.map((s) => (
          <button
            key={s}
            type="button"
            className={`st st-${s}${shown.has(s) ? "" : " off"}`}
            aria-pressed={shown.has(s)}
            onClick={() => toggle(s)}
          >
            {s}: {data.summary[s] ?? 0}
          </button>
        ))}
      </div>

      {rows.length ? (
        <table className="table">
          <thead>
            <tr>
              <th>Status</th>
              <th>Severity</th>
              <th>Finding</th>
              <th>Category</th>
              <th className="num">Base</th>
              <th className="num">New</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>
                  <span className={`st st-${r.status}`}>{r.status}</span>
                </td>
                <td>
                  {r.base_severity && r.new_severity && r.base_severity !== r.new_severity && (
                    <>
                      <span className={`sev sev-${r.base_severity}`}>{r.base_severity}</span> →{" "}
                    </>
                  )}
                  <span className={`sev sev-${r.severity}`}>{r.severity}</span>
                </td>
                <td>
                  {r.title}
                  <div className="muted small">{r.rule_id}</div>
                </td>
                <td>{r.category}</td>
                <td className="num">{r.base_count}</td>
                <td className={`num${r.new_count > r.base_count ? " up" : r.new_count < r.base_count ? " down" : ""}`}>
                  {r.new_count}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div className="empty">No findings with the selected status.</div>
      )}

      <h2>Tags that changed</h2>
      {data.tags.length ? (
        <table className="table">
          <thead>
            <tr>
              <th>Tag</th>
              <th>Change</th>
              <th className="num">Base lines</th>
              <th className="num">New lines</th>
              <th className="num">Base share</th>
              <th className="num">New share</th>
            </tr>
          </thead>
          <tbody>
            {data.tags.map((t) => (
              <tr key={`${t.tag}-${t.errors}`}>
                <td>
                  {t.tag}
                  {t.errors && <span className="muted small"> (E/F only)</span>}
                </td>
                <td className={t.change === "new" || t.change === "more" ? "up" : "down"}>
                  {t.change}
                  {t.factor !== null && ` ×${t.factor}`}
                </td>
                <td className="num">{formatNumber(t.base_count)}</td>
                <td className="num">{formatNumber(t.new_count)}</td>
                <td className="num">{t.base_share}%</td>
                <td className="num">{t.new_share}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div className="empty">No tag changed noticeably (share of lines 3× higher or lower).</div>
      )}
    </section>
  );
}

function SideRow({ label, get, data }: { label: string; get: (s: CompareSide) => string; data: CompareData }) {
  return (
    <tr>
      <td>{label}</td>
      <td>{get(data.base)}</td>
      <td>{get(data.new)}</td>
    </tr>
  );
}
