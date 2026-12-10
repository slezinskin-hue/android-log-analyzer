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
      <main className="dropzone" aria-label="Wczytywanie plików">
        <p className="dropzone-title">Upuść tutaj logcat, dumpsys albo bugreport</p>
        <p className="dropzone-note">Wczytywanie i analiza plików pojawią się w kolejnych fazach.</p>
      </main>
    </div>
  );
}

function BackendBadge({ state }: { state: BackendState }) {
  switch (state.kind) {
    case "checking":
      return <span className="badge">Łączenie z backendem…</span>;
    case "online":
      return <span className="badge badge-ok">Backend {state.version}</span>;
    case "offline":
      return (
        <span className="badge badge-err">
          Backend niedostępny — uruchom <code>ala serve</code>
        </span>
      );
  }
}
