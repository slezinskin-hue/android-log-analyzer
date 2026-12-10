import { useEffect, useMemo, useState } from "react";
import {
  api,
  type ActivityParsed,
  type AudioParsed,
  type BluetoothParsed,
  type CarServiceParsed,
  type CpuinfoParsed,
  type DumpsysList,
  type DumpsysParsed,
  type GfxinfoParsed,
  type MeminfoParsed,
  type PackageParsed,
  type ThermalParsed,
} from "../api";
import { fileName, formatBytes, formatKb, formatNumber } from "../format";

export function DumpsysView({ id, count }: { id: string; count: number }) {
  const [list, setList] = useState<DumpsysList | null>(null);
  const [selected, setSelected] = useState<number | null>(null);

  useEffect(() => {
    api
      .dumpsys(id)
      .then((l) => {
        setList(l);
        setSelected((cur) => cur ?? (l.sections.length ? l.sections[l.sections.length - 1]?.index ?? null : null));
      })
      .catch(() => setList({ sections: [], errors: [] }));
  }, [id, count]);

  if (!list) return <p className="muted">Loading…</p>;
  if (!list.sections.length && !list.errors.length) {
    return <div className="empty">No dumpsys data yet (live sessions take the first snapshot when they start).</div>;
  }

  return (
    <section className="dumpsys">
      <ul className="snapshot-list">
        {[...list.sections].reverse().map((s) => (
          <li key={s.index}>
            <button
              type="button"
              className={s.index === selected ? "active" : ""}
              onClick={() => setSelected(s.index)}
            >
              <span>
                {s.service}
                {s.kind && s.kind !== "generic" && <span className="tag-chip">parsed</span>}
              </span>
              <span className="muted small">
                {s.time ?? fileName(s.source_file)} · {formatBytes(s.size)}
              </span>
            </button>
          </li>
        ))}
        {list.errors.map((e, i) => (
          <li key={`err-${i}`}>
            <button type="button" disabled title={e.error ?? undefined}>
              <span>{e.service}</span>
              <span className="muted small">{e.time.replace("T", " ")} · failed</span>
            </button>
          </li>
        ))}
      </ul>
      <div className="snapshot-text">
        {selected === null ? <p className="muted">Choose a section.</p> : <Section id={id} index={selected} />}
      </div>
    </section>
  );
}

function Section({ id, index }: { id: string; index: number }) {
  const [parsed, setParsed] = useState<DumpsysParsed | null>(null);
  const [raw, setRaw] = useState<string | null>(null);
  const [mode, setMode] = useState<"summary" | "raw">("summary");
  const [filter, setFilter] = useState("");

  useEffect(() => {
    setParsed(null);
    setRaw(null);
    api
      .dumpsysParsed(id, index)
      .then((p) => {
        setParsed(p);
        setMode(p.kind === "generic" ? "raw" : "summary");
      })
      .catch(() => setMode("raw"));
  }, [id, index]);

  useEffect(() => {
    if (mode !== "raw" || raw !== null) return;
    api
      .dumpsysText(id, index)
      .then(setRaw)
      .catch((e: unknown) => setRaw(e instanceof Error ? e.message : String(e)));
  }, [id, index, mode, raw]);

  const shownRaw = useMemo(() => {
    const needle = filter.trim().toLowerCase();
    if (!raw || !needle) return raw ?? "Loading…";
    return raw
      .split("\n")
      .filter((l) => l.toLowerCase().includes(needle))
      .join("\n");
  }, [raw, filter]);

  return (
    <>
      <div className="toolbar">
        <div className="segmented">
          <button
            type="button"
            className={mode === "summary" ? "active" : ""}
            disabled={!parsed || parsed.kind === "generic"}
            onClick={() => setMode("summary")}
          >
            Summary
          </button>
          <button type="button" className={mode === "raw" ? "active" : ""} onClick={() => setMode("raw")}>
            Raw
          </button>
        </div>
        <input
          className="grow mono"
          placeholder={mode === "raw" ? "Show only lines containing…" : "Filter rows…"}
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
      </div>
      {mode === "raw" ? (
        <pre>{shownRaw}</pre>
      ) : parsed ? (
        <Summary parsed={parsed} filter={filter.trim().toLowerCase()} />
      ) : (
        <p className="muted">Loading…</p>
      )}
    </>
  );
}

function Summary({ parsed, filter }: { parsed: DumpsysParsed; filter: string }) {
  switch (parsed.kind) {
    case "meminfo":
      return <Meminfo p={parsed} filter={filter} />;
    case "cpuinfo":
      return <Cpuinfo p={parsed} filter={filter} />;
    case "gfxinfo":
      return <Gfxinfo p={parsed} filter={filter} />;
    case "package":
      return <Packages p={parsed} filter={filter} />;
    case "activity":
      return <Activity p={parsed} filter={filter} />;
    case "thermalservice":
      return <Thermal p={parsed} filter={filter} />;
    case "bluetooth_manager":
      return <Bluetooth p={parsed} filter={filter} />;
    case "car_service":
      return <CarService p={parsed} filter={filter} />;
    case "audio":
      return <Audio p={parsed} filter={filter} />;
    default:
      return <p className="muted">No structured view for this service; see Raw.</p>;
  }
}

const match = (filter: string, ...fields: (string | number | null | undefined)[]) =>
  !filter || fields.some((f) => f !== null && f !== undefined && String(f).toLowerCase().includes(filter));

function Meminfo({ p, filter }: { p: MeminfoParsed; filter: string }) {
  const t = p.totals;
  const freePct = t.total_ram_kb && t.free_ram_kb !== undefined ? (t.free_ram_kb / t.total_ram_kb) * 100 : null;
  const rows = p.processes.filter((x) => match(filter, x.name, x.pid));
  return (
    <>
      <div className="cards">
        <Card label="Total RAM" value={formatKb(t.total_ram_kb)} />
        <Card label="Free RAM" value={`${formatKb(t.free_ram_kb)}${freePct !== null ? ` (${freePct.toFixed(0)}%)` : ""}`} />
        <Card label="Used RAM" value={formatKb(t.used_ram_kb)} />
        <Card label="Lost RAM" value={formatKb(t.lost_ram_kb)} />
        <Card label="ZRAM" value={t.zram_physical_kb ? `${formatKb(t.zram_physical_kb)} for ${formatKb(t.swap_used_kb)}` : "-"} />
        <Card label="Status" value={t.status ?? "-"} />
      </div>
      <div className="grid2">
        <table className="table">
          <thead>
            <tr>
              <th>Process ({p.metric.toUpperCase()})</th>
              <th className="num">PID</th>
              <th className="num">Memory</th>
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, 40).map((x) => (
              <tr key={`${x.name}-${x.pid}`}>
                <td>
                  {x.name}
                  {x.activities && <span className="tag-chip">activities</span>}
                  {x.user > 0 && <span className="tag-chip">user {x.user}</span>}
                </td>
                <td className="num">{x.pid}</td>
                <td className="num">{formatKb(x.kb)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div>
          <GroupTable title="By OOM adjustment" rows={p.by_oom} />
          <GroupTable title="By category" rows={p.by_category} />
        </div>
      </div>
      {rows.length > 40 && <p className="muted small">Showing 40 of {rows.length} processes; filter to narrow.</p>}
    </>
  );
}

function GroupTable({ title, rows }: { title: string; rows: { name: string; kb: number }[] }) {
  if (!rows.length) return null;
  return (
    <table className="table" style={{ marginBottom: 12 }}>
      <thead>
        <tr>
          <th>{title}</th>
          <th className="num">Memory</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.name}>
            <td>{r.name}</td>
            <td className="num">{formatKb(r.kb)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Cpuinfo({ p, filter }: { p: CpuinfoParsed; filter: string }) {
  const rows = p.processes.filter((x) => match(filter, x.name, x.pid));
  const total = p.total ?? {};
  return (
    <>
      <div className="cards">
        <Card label="Load (1/5/15 min)" value={p.load ? p.load.join(" / ") : "-"} />
        <Card label="Total CPU" value={total.pct !== undefined ? `${total.pct}%` : "-"} />
        <Card label="User / kernel" value={`${total.user ?? "-"}% / ${total.kernel ?? "-"}%`} />
        <Card label="I/O wait" value={total.iowait !== undefined ? `${total.iowait}%` : "-"} />
      </div>
      {p.window?.span && <p className="muted small">Measured {p.window.span}. 100% = one full core.</p>}
      <table className="table">
        <thead>
          <tr>
            <th>Process</th>
            <th className="num">PID</th>
            <th className="num">CPU</th>
            <th className="num">User</th>
            <th className="num">Kernel</th>
          </tr>
        </thead>
        <tbody>
          {rows.slice(0, 50).map((x) => (
            <tr key={`${x.pid}-${x.name}`}>
              <td>
                {x.name}
                {x.state !== "running" && <span className="tag-chip">{x.state}</span>}
              </td>
              <td className="num">{x.pid}</td>
              <td className="num">{x.pct}%</td>
              <td className="num">{x.user}%</td>
              <td className="num">{x.kernel}%</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

function Gfxinfo({ p, filter }: { p: GfxinfoParsed; filter: string }) {
  const rows = [...p.apps]
    .filter((a) => match(filter, a.name, a.pid))
    .sort((a, b) => (b.janky_pct ?? 0) - (a.janky_pct ?? 0));
  return (
    <table className="table">
      <thead>
        <tr>
          <th>App</th>
          <th className="num">Frames</th>
          <th className="num">Janky</th>
          <th className="num">p50</th>
          <th className="num">p90</th>
          <th className="num">p99</th>
          <th className="num">Slow UI thread</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((a) => (
          <tr key={`${a.pid}-${a.name}`} className={(a.janky_pct ?? 0) >= 20 && a.frames >= 300 ? "warn" : ""}>
            <td>{a.name}</td>
            <td className="num">{formatNumber(a.frames)}</td>
            <td className="num">{a.janky_pct !== undefined ? `${a.janky_pct.toFixed(1)}%` : "-"}</td>
            <td className="num">{a.p50 ?? "-"} ms</td>
            <td className="num">{a.p90 ?? "-"} ms</td>
            <td className="num">{a.p99 ?? "-"} ms</td>
            <td className="num">{a.slow_ui_thread ?? "-"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Packages({ p, filter }: { p: PackageParsed; filter: string }) {
  const [systemToo, setSystemToo] = useState(false);
  const rows = p.packages.filter((x) => (systemToo || !x.system) && match(filter, x.name, x.version_name));
  return (
    <>
      <label className="small">
        <input type="checkbox" checked={systemToo} onChange={(e) => setSystemToo(e.target.checked)} /> Include
        system packages ({p.packages.filter((x) => x.system).length})
      </label>
      <table className="table">
        <thead>
          <tr>
            <th>Package</th>
            <th>Version</th>
            <th className="num">Code</th>
            <th className="num">Target SDK</th>
            <th>Last update</th>
            <th>Installer</th>
          </tr>
        </thead>
        <tbody>
          {rows.slice(0, 300).map((x) => (
            <tr key={x.name}>
              <td>
                {x.name}
                {x.system && <span className="tag-chip">system</span>}
              </td>
              <td>{x.version_name ?? "-"}</td>
              <td className="num">{x.version_code ?? "-"}</td>
              <td className="num">{x.target_sdk ?? "-"}</td>
              <td>{x.last_update ?? "-"}</td>
              <td>{x.installer ?? "-"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">{rows.length} packages shown</p>
    </>
  );
}

function Activity({ p, filter }: { p: ActivityParsed; filter: string }) {
  const rows = p.lru.filter((x) => match(filter, x.name, x.pid, x.adj, x.state));
  return (
    <>
      <div className="cards">
        <Card label="Resumed activity" value={p.resumed ?? "-"} />
        <Card label="Focused app" value={p.focused ?? "-"} />
        <Card label="Processes (LRU)" value={String(p.lru.length)} />
      </div>
      {rows.length > 0 && (
        <table className="table">
          <thead>
            <tr>
              <th className="num">#</th>
              <th>Importance</th>
              <th>State</th>
              <th>Process</th>
              <th className="num">PID</th>
              <th>Reason</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((x) => (
              <tr key={`${x.pid}-${x.index}`}>
                <td className="num">{x.index}</td>
                <td>{x.adj}</td>
                <td>{x.state}</td>
                <td>{x.name}</td>
                <td className="num">{x.pid}</td>
                <td>{x.reason ?? ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}

const yesNo = (v: boolean | null) => (v === null ? "-" : v ? "yes" : "no");

function Thermal({ p, filter }: { p: ThermalParsed; filter: string }) {
  const rows = p.temperatures.filter((t) => match(filter, t.name, t.type, t.status_name));
  return (
    <>
      <div className="cards">
        <Card label="Thermal status" value={p.status_name ?? "-"} />
        <Card label="Forced from shell" value={yesNo(p.override)} />
        <Card label="HAL ready" value={yesNo(p.hal_ready)} />
        <Card label="Cooling devices active" value={String(p.cooling.filter((c) => c.value > 0).length)} />
      </div>
      {rows.length > 0 && (
        <table className="table">
          <thead>
            <tr>
              <th>Sensor</th>
              <th>Type</th>
              <th className="num">°C</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((t) => (
              <tr key={t.name} className={t.status >= 3 ? "lvl-E" : t.status >= 2 ? "lvl-W" : undefined}>
                <td>{t.name}</td>
                <td>{t.type}</td>
                <td className="num">{t.value ?? "-"}</td>
                <td>{t.status_name}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}

function Bluetooth({ p, filter }: { p: BluetoothParsed; filter: string }) {
  const log = p.enable_log.filter((e) => match(filter, e.time, e.event));
  return (
    <>
      <div className="cards">
        <Card label="Enabled" value={yesNo(p.enabled)} />
        <Card label="State" value={p.state ?? "-"} />
        <Card label="Crashes since boot" value={p.crash_count === null ? "-" : String(p.crash_count)} />
        <Card label="BLE apps" value={p.ble_apps === null ? "-" : String(p.ble_apps)} />
        <Card label="Bonded devices" value={p.bonded_devices === null ? "-" : String(p.bonded_devices)} />
      </div>
      {log.length > 0 && (
        <table className="table">
          <thead>
            <tr>
              <th>Time</th>
              <th>Enable log</th>
            </tr>
          </thead>
          <tbody>
            {log.map((e, i) => (
              <tr key={i} className={/crash/i.test(e.event) ? "lvl-E" : undefined}>
                <td>{e.time}</td>
                <td>{e.event}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}

function CarService({ p, filter }: { p: CarServiceParsed; filter: string }) {
  const services = p.services.filter((s) => match(filter, s));
  return (
    <>
      <div className="cards">
        <Card label="Power state" value={p.power_state ?? "-"} />
        <Card label="Garage mode running" value={yesNo(p.garage_mode)} />
        <Card label="Driving state" value={p.driving_state ?? "-"} />
        <Card label="Current user" value={p.current_user === null ? "-" : String(p.current_user)} />
      </div>
      {services.length > 0 && <p className="muted small">Services in this dump: {services.join(", ")}</p>}
    </>
  );
}

function Audio({ p, filter }: { p: AudioParsed; filter: string }) {
  const focus = p.focus.filter((f) => match(filter, f.package, f.usage, f.gain));
  const streams = p.streams.filter((s) => match(filter, s.name, s.device));
  return (
    <>
      <div className="cards">
        <Card label="Ringer mode" value={p.ringer_mode ?? "-"} />
        <Card label="Focus holders" value={String(p.focus.length)} />
        <Card label="Muted streams" value={String(p.streams.filter((s) => s.muted).length)} />
      </div>
      {focus.length > 0 && (
        <table className="table">
          <thead>
            <tr>
              <th>Focus stack (last is top)</th>
              <th>Usage</th>
              <th>Gain</th>
              <th>Loss</th>
            </tr>
          </thead>
          <tbody>
            {focus.map((f, i) => (
              <tr key={i}>
                <td>{f.package}</td>
                <td>{f.usage ?? "-"}</td>
                <td>{f.gain ?? "-"}</td>
                <td>{f.loss ?? "-"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {streams.length > 0 && (
        <table className="table">
          <thead>
            <tr>
              <th>Stream</th>
              <th>Muted</th>
              <th className="num">Volume</th>
              <th>Device</th>
            </tr>
          </thead>
          <tbody>
            {streams.map((s) => (
              <tr key={s.name}>
                <td>{s.name}</td>
                <td>{yesNo(s.muted)}</td>
                <td className="num">{s.index === null ? "-" : `${s.index}${s.max !== null ? ` / ${s.max}` : ""}`}</td>
                <td>{s.device ?? "-"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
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
