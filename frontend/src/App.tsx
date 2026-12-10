import { useEffect, useState } from "react";
import { fetchHealth } from "./api";

type BackendState =
  | { kind: "checking" }
  | { kind: "online"; version: string }
  | { kind: "offline" };

export function App() {
  const [backend, setBackend] = useState<BackendState>({ kind: "checking" });

  useEffect(() => {
    const ctrl = new AbortController();
    fetchHealth(ctrl.signal)
      .then((h) => setBackend({ kind: "online", version: h.version }))
      .catch(() => {
        if (!ctrl.signal.aborted) setBackend({ kind: "offline" });
      });
    return () => ctrl.abort();
  }, []);

  return (
    <div className="app">
      <header className="app-header">
        <h1>Android Log Analyzer</h1>
        <BackendBadge state={backend} />
      </header>
      <main className="dropzone" aria-label="Load files">
        <p className="dropzone-title">Drop a logcat, dumpsys or bugreport file here</p>
        <p className="dropzone-note">Loading and analyzing files will arrive in upcoming phases.</p>
      </main>
    </div>
  );
}

function BackendBadge({ state }: { state: BackendState }) {
  switch (state.kind) {
    case "checking":
      return <span className="badge">Connecting to backend…</span>;
    case "online":
      return <span className="badge badge-ok">Backend {state.version}</span>;
    case "offline":
      return (
        <span className="badge badge-err">
          Backend unavailable — run <code>ala serve</code>
        </span>
      );
  }
}
