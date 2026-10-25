import { useEffect, useState } from "react";
import { ApiError, labToken } from "./api";
import { BatchLab } from "./pages/BatchLab";
import { Calibration } from "./pages/Calibration";
import { MatchLab } from "./pages/MatchLab";
import { Notebook } from "./pages/Notebook";
import { Players } from "./pages/Players";
import { useLab, useRoute } from "./state";

const PAGES: { id: string; label: string; title: string; intro: string }[] = [
  { id: "match", label: "Match lab", title: "Match lab", intro: "Play one match ball by ball and see why each ball went the way it did." },
  { id: "batch", label: "Batch runs", title: "Batch runs", intro: "Replay a fixture hundreds of times to measure what the engine does on average." },
  { id: "calibration", label: "Calibration", title: "Calibration", intro: "Check the engine against real international cricket after every change." },
  { id: "players", label: "Players", title: "Players", intro: "Every player in every year they played, plus curated legends, in either format." },
  { id: "notes", label: "Notebook", title: "Notebook", intro: "Observations, challenges, ideas and decisions, linked to the runs that prompted them." },
];

function Ball() {
  return (
    <svg className="brand-ball" viewBox="0 0 32 32" aria-hidden>
      <circle cx="16" cy="16" r="14" fill="var(--ball)" />
      <path d="M9 7.5c4.2 5.2 4.2 11.8 0 17M23 7.5c-4.2 5.2-4.2 11.8 0 17" stroke="var(--board-ink)" strokeWidth="1.5" fill="none" strokeDasharray="1.6 1.4" />
    </svg>
  );
}

function TokenGate() {
  const [value, setValue] = useState(labToken.get());
  return (
    <div className="panel" style={{ maxWidth: 480 }}>
      <h2>Access key needed</h2>
      <p className="hint">This engine is protected by a key. Paste the lab token (or the API key) from whoever deployed it. It stays in this browser.</p>
      <div className="row">
        <input type="text" value={value} onChange={(e) => setValue(e.target.value)} style={{ flex: 1 }} aria-label="Lab token" />
        <button className="btn btn-primary" onClick={() => { labToken.set(value.trim()); window.location.reload(); }}>Use token</button>
      </div>
    </div>
  );
}

export function App() {
  const { meta, metaError, needsKey } = useLab();
  const [route, go] = useRoute();
  const page = PAGES.find((p) => p.id === route) ?? PAGES[0];
  const [authProblem, setAuthProblem] = useState(false);
  useEffect(() => {
    const onReject = (e: PromiseRejectionEvent) => { if (e.reason instanceof ApiError && e.reason.status === 401) setAuthProblem(true); };
    window.addEventListener("unhandledrejection", onReject);
    return () => window.removeEventListener("unhandledrejection", onReject);
  }, []);
  const needToken = authProblem || needsKey || (meta?.lab_auth_required && !labToken.get());

  return (
    <div className="app">
      <aside className="rail">
        <div className="brand"><Ball /><div><div className="brand-name">Out Engine</div><div className="brand-sub">Engine lab</div></div></div>
        <nav aria-label="Sections">
          {PAGES.map((p) => <a key={p.id} href={`#/${p.id}`} aria-current={p.id === page.id ? "page" : undefined}>{p.label}</a>)}
        </nav>
        {meta && (
          <div className="rail-foot">
            Engine <strong>{meta.engine_version}</strong><br />
            Data <strong>{meta.bundle_version}</strong><br />
            Ball-by-ball data from Cricsheet
          </div>
        )}
      </aside>
      <main className="main">
        <header className="page-head">
          <div><h1>{page.title}</h1><p>{page.intro}</p></div>
        </header>
        {metaError && <div className="error" role="alert">{metaError}</div>}
        {needToken ? <TokenGate /> : meta && (
          <>
            {page.id === "match" && <MatchLab />}
            {page.id === "batch" && <BatchLab />}
            {page.id === "calibration" && <Calibration />}
            {page.id === "players" && <Players />}
            {page.id === "notes" && <Notebook go={go} />}
          </>
        )}
      </main>
    </div>
  );
}
