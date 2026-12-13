import { useEffect, useState } from "react";
import { api } from "./api";
import { Home } from "./components/Home";
import { CompareView } from "./components/CompareView";
import { SessionView } from "./components/SessionView";
import { TestCompareView, TestLab, TestRunView } from "./components/TestLab";
import { TestJobView } from "./components/TestLabRun";
import { TESTLAB_HREF, useRoute } from "./route";

type BackendState =
  | { kind: "checking" }
  | { kind: "online"; version: string }
  | { kind: "offline" };

export function App() {
  const route = useRoute();
  const [backend, setBackend] = useState<BackendState>({ kind: "checking" });

  useEffect(() => {
    const ctrl = new AbortController();
    api
      .health(ctrl.signal)
      .then((h) => setBackend({ kind: "online", version: h.version }))
      .catch(() => {
        if (!ctrl.signal.aborted) setBackend({ kind: "offline" });
      });
    return () => ctrl.abort();
  }, []);

  return (
    <div className="app">
      <header className="app-header">
        <a className="brand" href="#/">
          Android Log Analyzer
        </a>
        <nav className="app-nav">
          <a href="#/" className={route.page === "home" || route.page === "session" || route.page === "compare" ? "active" : ""}>
            Logs
          </a>
          <a href={TESTLAB_HREF} className={route.page.startsWith("test") ? "active" : ""}>
            Test Lab
          </a>
        </nav>
        <BackendBadge state={backend} />
      </header>
      {backend.kind === "offline" ? (
        <div className="notice error">
          The backend is not running. Start it with <code>python -m ala serve</code>.
        </div>
      ) : route.page === "session" ? (
        <SessionView key={route.id} id={route.id} tab={route.tab} />
      ) : route.page === "testlab" ? (
        <TestLab />
      ) : route.page === "testrun" ? (
        <TestRunView key={route.id} id={route.id} />
      ) : route.page === "testjob" ? (
        <TestJobView key={route.id} id={route.id} />
      ) : route.page === "testcompare" ? (
        <TestCompareView key={`${route.base}/${route.new}`} base={route.base} newer={route.new} />
      ) : route.page === "compare" ? (
        <CompareView key={`${route.base}/${route.new}`} base={route.base} newer={route.new} />
      ) : (
        <Home />
      )}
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
