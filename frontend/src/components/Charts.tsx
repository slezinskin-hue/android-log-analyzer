import type { Series } from "../api";

const W = 900;
const COLORS = ["var(--c1)", "var(--c2)", "var(--c3)", "var(--c4)", "var(--c5)", "var(--c6)", "var(--c7)"];

interface Props {
  labels: string[];
  series: Series[];
  format: (v: number) => string;
  height?: number;
  title: string;
}

/** A small multi-line chart; gaps (null) break the line. */
export function MultiLineChart({ labels, series, format, height = 160, title }: Props) {
  const values = series.flatMap((s) => s.values.filter((v): v is number => v !== null));
  if (labels.length < 2 || !values.length) return null;
  const peak = Math.max(...values);
  const low = Math.min(...values);
  // Scale to the data range (with a margin) so slow trends stay visible.
  const pad = (peak - low) * 0.15;
  const lo = peak === low ? 0 : Math.max(0, low - pad);
  const hi = peak === low ? peak || 1 : peak + pad;
  const step = W / (labels.length - 1);
  const y = (v: number) => height - ((v - lo) / (hi - lo)) * (height - 6) - 3;

  const segments = (vals: (number | null)[]) => {
    const parts: string[][] = [[]];
    vals.forEach((v, i) => {
      const last = parts[parts.length - 1];
      if (v === null) {
        if (last && last.length) parts.push([]);
        return;
      }
      last?.push(`${(i * step).toFixed(1)},${y(v).toFixed(1)}`);
    });
    return parts.filter((p) => p.length > 0);
  };

  return (
    <figure className="chart-figure">
      <svg className="chart" viewBox={`0 0 ${W} ${height}`} preserveAspectRatio="none" role="img" aria-label={title}>
        {series.map((s, si) =>
          segments(s.values).map((pts, pi) =>
            pts.length === 1 ? (
              <circle key={`${si}-${pi}`} cx={pts[0]?.split(",")[0]} cy={pts[0]?.split(",")[1]} r="3" fill={COLORS[si % COLORS.length]} />
            ) : (
              <polyline
                key={`${si}-${pi}`}
                fill="none"
                stroke={COLORS[si % COLORS.length]}
                strokeWidth="1.8"
                vectorEffect="non-scaling-stroke"
                points={pts.join(" ")}
              >
                <title>{s.name}</title>
              </polyline>
            ),
          ),
        )}
      </svg>
      <figcaption className="legend small muted">
        <span>
          {labels[0]} → {labels[labels.length - 1]} · axis {format(lo)} – {format(hi)}
        </span>
        <span className="legend-items">
          {series.map((s, i) => {
            const last = [...s.values].reverse().find((v) => v !== null);
            return (
              <span key={s.name} className="legend-item">
                <span className="swatch" style={{ background: COLORS[i % COLORS.length] }} />
                {s.name}
                {last !== undefined && last !== null && <span className="muted"> {format(last)}</span>}
              </span>
            );
          })}
        </span>
      </figcaption>
    </figure>
  );
}
