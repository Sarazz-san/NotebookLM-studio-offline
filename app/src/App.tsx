import { useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, type CatalogSource } from "./api";
import { formatSize, icons, labels } from "./labels";
import type { Artifact, Notebook } from "./types";
import { Viewer } from "./viewers";

const TYPE_ORDER = ["audio", "video", "slide-deck", "report", "infographic", "fantasy-map", "mind-map", "flashcards", "quiz", "data-table", "file"];

function messageFor(error: unknown): string {
  if (error instanceof ApiError && error.message === "SESSION_EXPIRED") return "Connectez votre compte NotebookLM pour télécharger ou actualiser le catalogue.";
  if (error instanceof Error) return error.message;
  return "Une erreur est survenue.";
}

function AuthPanel({ authenticated, onChange }: { authenticated: boolean | null; onChange: (value: boolean) => void }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  if (authenticated === null) return null;
  const login = async () => {
    setBusy(true);
    setMessage("");
    try {
      await api.login();
      onChange(true);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Connexion impossible.");
    } finally {
      setBusy(false);
    }
  };
  const logout = async () => {
    setBusy(true);
    try {
      await api.logout();
      onChange(false);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Déconnexion impossible.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="auth-panel">
      {message && <span className="auth-error">{message}</span>}
      {authenticated
        ? <button className="refresh" onClick={() => void logout()} disabled={busy}>Se déconnecter</button>
        : <button className="refresh" onClick={() => void login()} disabled={busy}>{busy ? "Connexion…" : "Se connecter à NotebookLM"}</button>}
      {!authenticated && <span className="auth-hint">Une fenêtre Chrome, Chromium ou Edge s’ouvre pour la connexion Google.</span>}
    </div>
  );
}

export function App() {
  const [notebooks, setNotebooks] = useState<Notebook[]>([]);
  const [selected, setSelected] = useState<Notebook | null>(null);
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [checked, setChecked] = useState<string[]>([]);
  const [active, setActive] = useState<Artifact | null>(null);
  const [query, setQuery] = useState("");
  const [artifactQuery, setArtifactQuery] = useState("");
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const reader = useRef<HTMLElement>(null);
  const [job, setJob] = useState<{ downloaded: number; total: number } | null>(null);
  const [catalog, setCatalog] = useState<CatalogSource>("remote");
  const [authenticated, setAuthenticated] = useState<boolean | null>(null);
  const [catalogComplete, setCatalogComplete] = useState(true);
  const [catalogError, setCatalogError] = useState("");
  const poll = useRef<number | null>(null);

  const load = async () => {
    setLoading(true);
    setError("");
    try {
      const result = await api.notebooks(true);
      setNotebooks(result.data);
      setCatalog(result.source);
      setCatalogComplete(result.complete);
      setCatalogError(result.data.find((notebook) => notebook.listing_error)?.listing_error ?? "");
    } catch (reason) {
      setError(messageFor(reason));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void api.authStatus().then((result) => setAuthenticated(result.authenticated)).catch(() => setAuthenticated(false));
    void load();
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") setActive(null); };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      if (poll.current) window.clearInterval(poll.current);
    };
  }, []);

  const open = async (notebook: Notebook) => {
    setSelected(notebook);
    setActive(null);
    setChecked([]);
    setArtifactQuery("");
    setOpening(true);
    setError("");
    try {
      const result = await api.artifacts(notebook.id, true);
      setArtifacts(result.data);
      setCatalog(result.source);
      setCatalogComplete(result.complete);
      setCatalogError("");
    } catch (reason) {
      setArtifacts([]);
      setCatalogComplete(false);
      setError(messageFor(reason));
    } finally {
      setOpening(false);
    }
  };

  const visible = useMemo(() => notebooks.filter((notebook) => notebook.title.toLowerCase().includes(query.toLowerCase())), [notebooks, query]);
  const shownArtifacts = useMemo(() => {
    const needle = artifactQuery.trim().toLowerCase();
    if (!needle) return artifacts;
    return artifacts.filter((artifact) => artifact.title.toLowerCase().includes(needle) || (labels[artifact.type] ?? artifact.type).toLowerCase().includes(needle));
  }, [artifacts, artifactQuery]);
  const grouped = useMemo(() => {
    const groups = Object.groupBy(shownArtifacts, (artifact) => artifact.type);
    return Object.entries(groups).sort(([left], [right]) => {
      const leftRank = TYPE_ORDER.indexOf(left);
      const rightRank = TYPE_ORDER.indexOf(right);
      return (leftRank === -1 ? TYPE_ORDER.length : leftRank) - (rightRank === -1 ? TYPE_ORDER.length : rightRank) || left.localeCompare(right);
    });
  }, [shownArtifacts]);
  const canDownload = authenticated === true && catalog === "remote";

  useEffect(() => {
    if (!active || window.innerWidth > 980) return;
    reader.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [active]);

  const download = async (ids: string[]) => {
    if (!selected || !ids.length || !canDownload) return;
    const heavy = ids.some((id) => ["audio", "video"].includes(artifacts.find((artifact) => artifact.id === id)?.type ?? ""));
    if (heavy && !window.confirm("Ce téléchargement contient de l’audio ou de la vidéo. Continuer ?")) return;
    try {
      const chosen = ids.flatMap((id) => {
        const artifact = artifacts.find((item) => item.id === id);
        return artifact ? [artifact] : [];
      });
      const response = await api.download(selected.id, chosen, heavy);
      setJob({ downloaded: 0, total: ids.length });
      if (poll.current) window.clearInterval(poll.current);
      poll.current = window.setInterval(async () => {
        try {
          const state = await api.job(response.job_id);
          setJob({ downloaded: state.downloaded, total: state.total });
          if (state.state === "completed" || state.state === "failed") {
            if (poll.current) window.clearInterval(poll.current);
            poll.current = null;
            setJob(null);
            await open(selected);
            if (state.failures.length) {
              const cause = state.failures[0]?.cause;
              setError(`${state.failures.length} téléchargement(s) en échec.${cause ? ` ${cause}` : ""}`);
            }
          }
        } catch (reason) {
          if (poll.current) window.clearInterval(poll.current);
          poll.current = null;
          setJob(null);
          setError(messageFor(reason));
        }
      }, 500);
    } catch (reason) {
      setError(messageFor(reason));
    }
  };

  const lightIds = artifacts.filter((artifact) => artifact.state !== "downloaded" && !["audio", "video"].includes(artifact.type)).map((artifact) => artifact.id);

  return (
    <main className={selected && active ? "reading" : undefined}>
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark">✦</span>
          <div>
            <span className="eyebrow">GEMINI NOTEBOOK · HORS LIGNE</span>
            <strong>Studio Offline</strong>
          </div>
        </div>
        <div className="topbar-actions">
          <AuthPanel authenticated={authenticated} onChange={(value) => { setAuthenticated(value); void load(); }} />
          <button className="refresh" onClick={() => void load()} disabled={loading}><span>↻</span> Actualiser</button>
        </div>
      </header>
      {catalog === "local" && <div className="notice" role="status">Bibliothèque locale. Les fichiers déjà téléchargés restent lisibles sans session NotebookLM.</div>}
      {!catalogComplete && <div className="notice" role="status">Certains notebooks ou artefacts n’ont pas pu être lus en entier. Actualisez pour réessayer ; les fichiers déjà téléchargés restent disponibles.{catalogError ? ` ${catalogError}` : ""}</div>}
      {error && <div className="notice error" role="alert">{error}</div>}
      {!selected ? (
        <>
          <section className="hero">
            <span className="eyebrow">VOTRE ESPACE DE LECTURE</span>
            <h1>Vos idées, enfin disponibles partout.</h1>
            <p>Choisissez les artefacts à garder hors ligne et retrouvez-les dans une bibliothèque calme et personnelle.</p>
          </section>
          <div className="toolbar">
            <label className="search"><span>⌕</span><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Rechercher un notebook…" /></label>
            <span className="result-count">{visible.length} notebook{visible.length === 1 ? "" : "s"}</span>
          </div>
          {!visible.length && !loading && <div className="notice">Aucun notebook dans la bibliothèque locale. Connectez-vous pour parcourir NotebookLM.</div>}
          <section className="grid">
            {visible.map((notebook) => (
              <button className="card" key={notebook.id} onClick={() => void open(notebook)}>
                <div className="card-top"><span className="card-icon">✦</span><span className="arrow">↗</span></div>
                <h2>{notebook.title}</h2>
                <p>{notebook.artifacts_unavailable ? "Artefacts non lus" : Object.entries(notebook.counts).map(([kind, count]) => `${count} ${labels[kind] ?? kind}`).join(" · ") || "Aucun artefact"}</p>
                <div className="card-foot"><strong>{notebook.downloaded}</strong><span>disponible{notebook.downloaded === 1 ? "" : "s"} hors ligne</span></div>
              </button>
            ))}
          </section>
        </>
      ) : (
        <>
          <button className="back" onClick={() => { setSelected(null); setActive(null); }}>← Tous les notebooks</button>
          <section className="notebook-head">
            <div>
              <span className="eyebrow">NOTEBOOK</span>
              <h1>{selected.title}</h1>
              <p>{!catalogComplete && !artifacts.length ? "Les artefacts de ce notebook n’ont pas pu être lus." : `${artifacts.length} artefact${artifacts.length === 1 ? "" : "s"} · ${artifacts.filter((artifact) => artifact.state === "downloaded").length} hors ligne`}</p>
            </div>
            <div className="actions">
              <button onClick={() => void download(lightIds)} disabled={!canDownload || !lightIds.length}>Télécharger les types légers</button>
              <button className="primary" onClick={() => void download(checked)} disabled={!canDownload || !checked.length}>Télécharger la sélection</button>
            </div>
          </section>
          <div className={`workspace${active ? " with-reader" : ""}`}>
            {active && (
              <aside className="viewer embedded" key={active.id} ref={reader}>
                <div className="viewer-head">
                  <div><span className="eyebrow">LECTEUR · {(labels[active.type] ?? active.type).toUpperCase()}</span><h2>{active.title}</h2></div>
                  <button type="button" onClick={() => setActive(null)}>Fermer</button>
                </div>
                <Viewer artifact={active} />
              </aside>
            )}
            <section className="artifact-list">
              <div className="list-toolbar">
                <label className="search"><span>⌕</span><input value={artifactQuery} onChange={(event) => setArtifactQuery(event.target.value)} placeholder="Filtrer les artefacts…" /></label>
                <span className="result-count">{shownArtifacts.length} artefact{shownArtifacts.length === 1 ? "" : "s"}</span>
              </div>
              {opening && <div className="notice" role="status">Lecture du notebook…</div>}
              {!opening && !artifacts.length && <div className="notice">{!catalogComplete ? "Les artefacts de ce notebook n’ont pas pu être lus." : "Aucun artefact dans ce notebook."}</div>}
              {!opening && artifacts.length > 0 && !shownArtifacts.length && <div className="notice">Aucun artefact ne correspond à ce filtre.</div>}
              {grouped.map(([type, items]) => (
                <div className="group" key={type}>
                  <div className="group-title"><span>{icons[type] ?? "•"}</span><h2>{labels[type] ?? type}</h2><small>{items?.length ?? 0}</small></div>
                  {items?.map((artifact) => (
                    <div className={`artifact ${artifact.state}${active?.id === artifact.id ? " active" : ""}`} key={artifact.id}>
                      <input type="checkbox" aria-label={`Sélectionner ${artifact.title}`} checked={checked.includes(artifact.id)} onChange={(event) => setChecked(event.target.checked ? [...checked, artifact.id] : checked.filter((id) => id !== artifact.id))} disabled={!canDownload || artifact.state === "downloaded"} />
                      <span className="artifact-icon">{icons[artifact.type] ?? "•"}</span>
                      <button type="button" className="artifact-copy" onClick={() => artifact.state === "downloaded" && setActive(artifact)} disabled={artifact.state !== "downloaded"}>
                        <b>{artifact.title}</b>
                        <small>{artifact.state === "downloaded" ? "Disponible hors ligne" : artifact.state === "failed" ? "Téléchargement en échec" : "Sur Google"}{formatSize(artifact.size)}</small>
                      </button>
                      <button type="button" className="open-button" onClick={() => artifact.state === "downloaded" && setActive(artifact)} disabled={artifact.state !== "downloaded"}>{artifact.state === "downloaded" ? (active?.id === artifact.id ? "Ouvert" : "Visualiser") : "À télécharger"}</button>
                    </div>
                  ))}
                </div>
              ))}
            </section>
          </div>
          {job && <div className="notice progress" aria-live="polite">Téléchargement en cours… {job.downloaded} / {job.total}</div>}
        </>
      )}
    </main>
  );
}
