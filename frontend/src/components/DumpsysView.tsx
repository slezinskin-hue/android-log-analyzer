import { useEffect, useMemo, useState } from "react";
import { api, type Snapshot } from "../api";
import { formatBytes } from "../format";

export function DumpsysView({ id, count }: { id: string; count: number }) {
  const [snapshots, setSnapshots] = useState<Snapshot[]>([]);
  const [selected, setSelected] = useState<number | null>(null);
  const [text, setText] = useState<string>("");
  const [filter, setFilter] = useState("");

  useEffect(() => {
    api
      .dumpsys(id)
      .then(setSnapshots)
      .catch(() => setSnapshots([]));
  }, [id, count]);

  useEffect(() => {
    if (selected === null) return;
    setText("Loading…");
    api
      .dumpsysText(id, selected)
      .then(setText)
      .catch((e: unknown) => setText(e instanceof Error ? e.message : String(e)));
  }, [id, selected]);

  const shown = useMemo(() => {
    const needle = filter.trim().toLowerCase();
    if (!needle) return text;
    return text
      .split("\n")
      .filter((line) => line.toLowerCase().includes(needle))
      .join("\n");
  }, [text, filter]);

  if (!snapshots.length) {
    return <div className="empty">No dumpsys snapshots yet (the first one is taken when the session starts).</div>;
  }

  return (
    <section className="dumpsys">
      <ul className="snapshot-list">
        {snapshots
          .map((s, i) => ({ s, i }))
          .reverse()
          .map(({ s, i }) => (
            <li key={i}>
              <button
                type="button"
                className={i === selected ? "active" : ""}
                disabled={!!s.error}
                onClick={() => setSelected(i)}
                title={s.error ?? undefined}
              >
                <span>{s.service}</span>
                <span className="muted small">
                  {s.time.replace("T", " ")} · {s.error ? "failed" : formatBytes(s.size)}
                </span>
              </button>
            </li>
          ))}
      </ul>
      <div className="snapshot-text">
        {selected === null ? (
          <p className="muted">Choose a snapshot.</p>
        ) : (
          <>
            <input
              className="mono"
              placeholder="Show only lines containing…"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            />
            <pre>{shown}</pre>
          </>
        )}
      </div>
    </section>
  );
}
