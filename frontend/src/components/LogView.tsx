import { useVirtualizer } from "@tanstack/react-virtual";
import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { api, type LogRow } from "../api";
import { buildQuery, levelChar } from "../format";
import type { Jump } from "./SessionView";

const PAGE = 200;
const ROW_HEIGHT = 20;
const LEVELS = [
  ["", "All levels"],
  ["D", "Debug+"],
  ["I", "Info+"],
  ["W", "Warning+"],
  ["E", "Error+"],
] as const;

interface Props {
  id: string;
  active: boolean;
  lines: number;
  jump: Jump | null;
}

export function LogView({ id, active, lines, jump }: Props) {
  const [text, setText] = useState("");
  const [minLevel, setMinLevel] = useState("");
  const [query, setQuery] = useState("");
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [follow, setFollow] = useState(active);
  const [highlight, setHighlight] = useState<number | null>(null);
  const [, redraw] = useReducer((x: number) => x + 1, 0);

  const rows = useRef(new Map<number, LogRow>());
  const pages = useRef(new Set<number>());
  const generation = useRef(0);
  const scroller = useRef<HTMLDivElement>(null);

  const virt = useVirtualizer({
    count: total,
    getScrollElement: () => scroller.current,
    estimateSize: () => ROW_HEIGHT,
    overscan: 40,
  });

  useEffect(() => {
    const t = window.setTimeout(() => setQuery(buildQuery(minLevel, text)), 300);
    return () => window.clearTimeout(t);
  }, [text, minLevel]);

  const loadPage = useCallback(
    async (page: number) => {
      if (pages.current.has(page)) return;
      pages.current.add(page);
      const gen = generation.current;
      try {
        const res = await api.logs(id, query, page * PAGE, PAGE);
        if (gen !== generation.current) return;
        res.rows.forEach((row, i) => rows.current.set(page * PAGE + i, row));
        setTotal(res.total);
        setError(null);
        redraw();
      } catch (e) {
        pages.current.delete(page);
        if (gen === generation.current) setError(e instanceof Error ? e.message : String(e));
      }
    },
    [id, query],
  );

  // New query: drop everything and start again from the top.
  useEffect(() => {
    generation.current += 1;
    rows.current.clear();
    pages.current.clear();
    setHighlight(null);
    setTotal(0);
    void loadPage(0);
  }, [loadPage]);

  // Live: the log grows; refresh the count and the last (partial) page.
  useEffect(() => {
    if (!active) return;
    const gen = generation.current;
    api
      .logs(id, query, 0, 1)
      .then((res) => {
        if (gen !== generation.current) return;
        setTotal((old) => {
          if (old > 0) pages.current.delete(Math.floor((old - 1) / PAGE));
          return res.total;
        });
      })
      .catch(() => undefined);
  }, [id, query, lines, active]);

  // Load the pages that are on screen.
  const items = virt.getVirtualItems();
  const firstIndex = items[0]?.index ?? 0;
  const lastIndex = items[items.length - 1]?.index ?? 0;
  useEffect(() => {
    if (!total) return;
    for (let p = Math.floor(firstIndex / PAGE); p <= Math.floor(lastIndex / PAGE); p++) void loadPage(p);
  }, [firstIndex, lastIndex, total, loadPage]);

  useEffect(() => {
    if (follow && total > 0) virt.scrollToIndex(total - 1, { align: "end" });
  }, [follow, total, virt]);

  // "Show in log" from a finding: find the row, then scroll once the list is long enough.
  const pendingScroll = useRef<number | null>(null);
  useEffect(() => {
    if (!jump) return;
    setFollow(false);
    api
      .locate(id, jump.source_file, jump.start_line, query)
      .then(({ index }) => {
        if (index === null) return;
        pendingScroll.current = index;
        setHighlight(index);
      })
      .catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- run once per jump
  }, [jump?.nonce]);

  useEffect(() => {
    const target = pendingScroll.current;
    if (target === null || total <= target) return;
    pendingScroll.current = null;
    virt.scrollToIndex(target, { align: "center" });
  }, [total, highlight, virt]);

  const onScroll = () => {
    const el = scroller.current;
    if (el && follow && el.scrollTop + el.clientHeight < el.scrollHeight - ROW_HEIGHT * 3) setFollow(false);
  };

  return (
    <section className="log-view">
      <div className="toolbar">
        <select value={minLevel} onChange={(e) => setMinLevel(e.target.value)} aria-label="Minimum level">
          {LEVELS.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
        <input
          className="grow mono"
          placeholder='Filter: tag:Bt* proc:com.example.* -tag:chatty "timeout" /fail(ed|ure)/'
          value={text}
          onChange={(e) => setText(e.target.value)}
          aria-label="Log filter"
        />
        {active && (
          <label className="small">
            <input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> Follow
          </label>
        )}
        <span className="muted small">{total.toLocaleString("en-US")} lines</span>
      </div>
      {error && <p className="error-text">{error}</p>}
      <div className="log-scroll" ref={scroller} onScroll={onScroll}>
        <div style={{ height: virt.getTotalSize(), position: "relative" }}>
          {items.map((item) => {
            const row = rows.current.get(item.index);
            const lvl = row ? levelChar(row.level) : "";
            return (
              <div
                key={item.key}
                className={`log-row lvl-${lvl}${item.index === highlight ? " hl" : ""}`}
                style={{ height: item.size, transform: `translateY(${item.start}px)` }}
                title={row?.process ?? undefined}
              >
                {row ? (
                  <>
                    <span className="ln">{row.line_no}</span>
                    <span className="ts">{row.ts_raw}</span>
                    <span className="pid">{row.pid ?? ""}</span>
                    <span className="pid">{row.tid ?? ""}</span>
                    <span className="lv">{lvl}</span>
                    <span className="tag">{row.tag}</span>
                    <span className="msg">{row.message}</span>
                  </>
                ) : (
                  <span className="muted">…</span>
                )}
              </div>
            );
          })}
        </div>
        {!total && !error && <div className="empty">No lines match.</div>}
      </div>
      <details className="small muted help">
        <summary>Filter syntax</summary>
        <code>level:E</code> level E and above · <code>tag:Bt*</code> tag (wildcards) ·{" "}
        <code>proc:com.example.*</code> process · <code>pid:123</code> · <code>"two words"</code> text ·{" "}
        <code>/regex/</code> message regex · <code>-term</code> excludes · terms are combined with AND.
      </details>
    </section>
  );
}
