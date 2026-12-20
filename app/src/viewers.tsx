import { useEffect, useLayoutEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type WheelEvent as ReactWheelEvent } from "react";
import * as pdfjsLib from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import { renderMarkdown } from "./markdown";
import { parseCsv, parseFlashcards, parseMindMap, parseQuiz, type MindNode as MindNodeData } from "./parsers";
import { fileUrl, labels } from "./labels";
import { sniffBytes, type SniffedKind } from "./sniff";
import type { Artifact } from "./types";

pdfjsLib.GlobalWorkerOptions.workerSrc = workerUrl;

export function Viewer({ artifact }: { artifact: Artifact }) {
  const file = artifact.files?.[0];
  if (!file) return <div className="empty-viewer">Cet artefact n’est pas encore disponible hors ligne.</div>;
  const url = fileUrl(file.path);
  if (artifact.type === "audio") return <MediaPlayer url={url} kind="audio" title={artifact.title} />;
  if (artifact.type === "video") return <MediaPlayer url={url} kind="video" title={artifact.title} />;
  if (artifact.type === "infographic" || artifact.type === "fantasy-map") return <ImageStage url={url} title={artifact.title} />;
  if (artifact.type === "report") return <ReportViewer url={url} />;
  if (artifact.type === "data-table") return <CsvViewer url={url} />;
  if (artifact.type === "quiz" || artifact.type === "flashcards" || artifact.type === "mind-map") {
    return <JsonViewer url={url} type={artifact.type} artifactId={artifact.id} />;
  }
  if (artifact.type === "slide-deck") return <SlideStage url={url} title={artifact.title} />;
  return <FileViewer url={url} path={file.path} mime={file.format} title={artifact.title} artifactId={artifact.id} />;
}

function MediaPlayer({ url, kind, title }: { url: string; kind: "audio" | "video"; title: string }) {
  const audio = useRef<HTMLAudioElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  const [rate, setRate] = useState(1);
  useEffect(() => {
    const element = kind === "audio" ? audio.current : video.current;
    if (element) element.playbackRate = rate;
  }, [rate, kind]);
  return (
    <div className="media-player">
      {kind === "audio"
        ? <audio ref={audio} className="media" controls src={url} aria-label={title} />
        : <video ref={video} className="media video-stage" controls src={url} aria-label={title} />}
      <label className="rate">
        Vitesse
        <select value={rate} onChange={(event) => setRate(Number(event.target.value))}>
          {[0.75, 1, 1.25, 1.5, 2].map((value) => <option key={value} value={value}>{value}×</option>)}
        </select>
      </label>
    </div>
  );
}

function ImageStage({ url, title }: { url: string; title: string }) {
  const stage = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(1);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const drag = useRef<{ x: number; y: number; ox: number; oy: number } | null>(null);
  const onWheel = (event: ReactWheelEvent) => {
    event.preventDefault();
    setScale((value) => Math.min(6, Math.max(0.4, value + (event.deltaY < 0 ? 0.15 : -0.15))));
  };
  const onPointerDown = (event: ReactPointerEvent) => {
    drag.current = { x: event.clientX, y: event.clientY, ox: offset.x, oy: offset.y };
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const onPointerMove = (event: ReactPointerEvent) => {
    if (!drag.current) return;
    setOffset({ x: drag.current.ox + event.clientX - drag.current.x, y: drag.current.oy + event.clientY - drag.current.y });
  };
  return (
    <div className="image-stage-wrap">
      <div className="stage-toolbar">
        <button type="button" onClick={() => setScale((value) => Math.min(6, value + 0.25))}>Zoom +</button>
        <button type="button" onClick={() => setScale((value) => Math.max(0.4, value - 0.25))}>Zoom −</button>
        <button type="button" onClick={() => { setScale(1); setOffset({ x: 0, y: 0 }); }}>Ajuster</button>
        <button type="button" onClick={() => void stage.current?.requestFullscreen()}>Plein écran</button>
      </div>
      <div
        ref={stage}
        className="image-stage"
        onWheel={onWheel}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={() => { drag.current = null; }}
      >
        <img src={url} alt={title} style={{ transform: `translate(${offset.x}px, ${offset.y}px) scale(${scale})` }} draggable={false} />
      </div>
    </div>
  );
}

function SlideStage({ url, title }: { url: string; title: string }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(0);
  const [error, setError] = useState(false);

  useEffect(() => { setPage(1); }, [url]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "ArrowRight" || event.key === " ") {
        event.preventDefault();
        setPage((value) => Math.min(pages || value, value + 1));
      }
      if (event.key === "ArrowLeft") {
        event.preventDefault();
        setPage((value) => Math.max(1, value - 1));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pages]);

  useEffect(() => {
    let cancelled = false;
    setError(false);
    void pdfjsLib.getDocument({ url }).promise.then(async (doc) => {
      if (cancelled) return;
      setPages(doc.numPages);
      const current = Math.min(page, doc.numPages);
      const pdfPage = await doc.getPage(current);
      if (cancelled || !canvas.current || !stage.current) return;
      const base = pdfPage.getViewport({ scale: 1 });
      const width = Math.max(280, stage.current.clientWidth - 16);
      const height = Math.max(220, window.innerHeight - 240);
      const scale = Math.min(width / base.width, height / base.height) * (window.devicePixelRatio || 1);
      const viewport = pdfPage.getViewport({ scale });
      canvas.current.width = viewport.width;
      canvas.current.height = viewport.height;
      canvas.current.style.width = `${viewport.width / (window.devicePixelRatio || 1)}px`;
      canvas.current.style.height = `${viewport.height / (window.devicePixelRatio || 1)}px`;
      await pdfPage.render({ canvas: canvas.current, canvasContext: canvas.current.getContext("2d")!, viewport }).promise;
    }).catch(() => setError(true));
    return () => { cancelled = true; };
  }, [url, page]);

  if (error) return <div className="empty-viewer">Impossible d’afficher ces slides. <a href={url} download>Télécharger le fichier</a></div>;
  return (
    <div className="slide-stage" ref={stage}>
      <canvas className="pdf-canvas" ref={canvas} aria-label={`${title}, diapositive ${page}`} />
      <div className="pdf-pager">
        <button type="button" onClick={() => setPage((value) => Math.max(1, value - 1))} disabled={page <= 1}>Précédente</button>
        <span>{pages ? `${page} / ${pages}` : "Chargement…"}</span>
        <button type="button" onClick={() => setPage((value) => Math.min(pages || value, value + 1))} disabled={!pages || page >= pages}>Suivante</button>
        <button type="button" onClick={() => void stage.current?.requestFullscreen()}>Plein écran</button>
      </div>
      <p className="viewer-hint">Flèches ou espace pour changer de diapositive.</p>
    </div>
  );
}

function ReportViewer({ url }: { url: string }) {
  const [html, setHtml] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    setHtml("");
    setError("");
    void fetch(url).then((response) => {
      if (!response.ok) throw new Error("Rapport introuvable.");
      return response.text();
    }).then((text) => setHtml(renderMarkdown(text))).catch((reason: unknown) => {
      setError(reason instanceof Error ? reason.message : "Lecture impossible.");
    });
  }, [url]);
  if (error) return <div className="empty-viewer">{error}</div>;
  if (!html) return <div className="empty-viewer">Chargement…</div>;
  return <article className="markdown-viewer" dangerouslySetInnerHTML={{ __html: html }} />;
}

function CsvViewer({ url }: { url: string }) {
  const [rows, setRows] = useState<string[][] | null>(null);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  useEffect(() => {
    setRows(null);
    setError("");
    setQuery("");
    void fetch(url).then((response) => response.text()).then((text) => setRows(parseCsv(text))).catch(() => setError("Tableau illisible."));
  }, [url]);
  if (error) return <div className="empty-viewer">{error}</div>;
  if (!rows) return <div className="empty-viewer">Chargement…</div>;
  const header = rows[0] ?? [];
  const body = rows.slice(1).filter((row) => !query || row.some((cell) => cell.toLowerCase().includes(query.toLowerCase())));
  return (
    <div className="table-viewer">
      <label className="search table-search"><span>⌕</span><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Filtrer le tableau…" /></label>
      <div className="table-wrap">
        <table>
          <thead><tr>{header.map((cell, index) => <th key={index}>{cell}</th>)}</tr></thead>
          <tbody>
            {body.map((row, index) => (
              <tr key={index}>{row.map((cell, cellIndex) => <td key={cellIndex}>{cell}</td>)}</tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="viewer-hint">{body.length} ligne{body.length === 1 ? "" : "s"}</p>
    </div>
  );
}

function JsonViewer({ url, type, artifactId }: { url: string; type: Artifact["type"]; artifactId: string }) {
  const [data, setData] = useState<unknown>(null);
  const [bad, setBad] = useState(false);
  useEffect(() => {
    setData(null);
    setBad(false);
    void fetch(url).then((response) => response.json()).then(setData).catch(() => setBad(true));
  }, [url]);
  if (bad) return <div className="empty-viewer">Format {labels[type]} inattendu. <a href={url} download>Télécharger le JSON</a></div>;
  if (data === null) return <div className="empty-viewer">Chargement…</div>;
  if (type === "mind-map") {
    const root = parseMindMap(data);
    return root ? <MindMapStage root={root} /> : <div className="empty-viewer">Format mind map inattendu.</div>;
  }
  if (type === "quiz") return <QuizView data={data} />;
  return <FlashcardView data={data} artifactId={artifactId} />;
}

function QuizView({ data }: { data: unknown }) {
  const questions = parseQuiz(data);
  const [index, setIndex] = useState(0);
  const [answers, setAnswers] = useState<Record<number, { choice: string; checked: boolean }>>({});
  const [hints, setHints] = useState<Record<number, boolean>>({});
  const [done, setDone] = useState(false);
  const score = questions.reduce((total, question, questionIndex) => {
    const answer = answers[questionIndex];
    return total + (answer?.choice && question.answer && answer.choice === question.answer ? 1 : 0);
  }, 0);
  const answered = questions.reduce((total, _, questionIndex) => total + (answers[questionIndex]?.choice ? 1 : 0), 0);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.target instanceof HTMLTextAreaElement) return;
      if (event.target instanceof HTMLInputElement && event.target.type !== "radio") return;
      if (done || !questions.length) return;
      if (event.key === "ArrowRight") {
        event.preventDefault();
        if (index >= questions.length - 1) setDone(true);
        else setIndex((value) => value + 1);
      }
      if (event.key === "ArrowLeft") {
        event.preventDefault();
        setIndex((value) => Math.max(0, value - 1));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [done, index, questions.length]);
  if (!questions.length) return <div className="empty-viewer">Aucune question lisible dans ce quiz.</div>;
  if (done) {
    return (
      <div className="quiz study">
        <p className="quiz-score">{score} / {questions.length} bonnes réponses</p>
        <p className="viewer-hint">{answered} question{answered === 1 ? "" : "s"} répondue{answered === 1 ? "" : "s"}{answered < questions.length ? ` · ${questions.length - answered} laissée${questions.length - answered === 1 ? "" : "s"} sans réponse` : ""}</p>
        <button type="button" className="refresh" onClick={() => { setIndex(0); setAnswers({}); setHints({}); setDone(false); }}>Recommencer</button>
      </div>
    );
  }
  const question = questions[index];
  const current = answers[index] ?? { choice: "", checked: false };
  const setChoice = (choice: string) => setAnswers((currentAnswers) => ({ ...currentAnswers, [index]: { choice, checked: false } }));
  return (
    <div className="quiz study">
      <div className="quiz-progress" aria-hidden="true"><span style={{ width: `${((index + 1) / questions.length) * 100}%` }} /></div>
      <p className="viewer-hint">Question {index + 1} / {questions.length}</p>
      <article>
        <b>{question.question}</b>
        {question.options.map((option) => {
          const selected = current.choice === option;
          const state = current.checked && question.answer ? (option === question.answer ? "correct" : selected ? "wrong" : "") : "";
          return (
            <label key={option} className={`quiz-option ${state}${selected ? " selected" : ""}`}>
              <input type="radio" name="quiz-choice" checked={selected} disabled={current.checked} onChange={() => setChoice(option)} />
              {option}
            </label>
          );
        })}
        {question.hint && !current.checked && <button type="button" className="open-button" onClick={() => setHints((currentHints) => ({ ...currentHints, [index]: true }))}>Voir l’indice</button>}
        {hints[index] && question.hint && <small>{question.hint}</small>}
        {current.checked && question.explanation && <small>{question.explanation}</small>}
      </article>
      <div className="quiz-nav">
        <button type="button" className="refresh" disabled={index <= 0} onClick={() => setIndex((value) => value - 1)}>Précédente</button>
        <button type="button" className="refresh" disabled={!current.choice || current.checked} onClick={() => setAnswers((currentAnswers) => ({ ...currentAnswers, [index]: { choice: current.choice, checked: true } }))}>Vérifier</button>
        <button type="button" className="refresh" onClick={() => { if (index >= questions.length - 1) setDone(true); else setIndex((value) => value + 1); }}>{index >= questions.length - 1 ? "Voir le score" : "Suivante"}</button>
      </div>
      <p className="viewer-hint">Précédente et Suivante restent disponibles même sans réponse. Flèches du clavier pour naviguer.</p>
    </div>
  );
}

function FlashcardView({ data, artifactId }: { data: unknown; artifactId: string }) {
  const cards = parseFlashcards(data);
  const storageKey = `studio-cards-${artifactId}`;
  const [order, setOrder] = useState<number[]>(() => cards.map((_, index) => index));
  const [cursor, setCursor] = useState(0);
  const [revealed, setRevealed] = useState(false);
  const [review, setReview] = useState<number[]>(() => {
    try { return JSON.parse(localStorage.getItem(storageKey) || "[]") as number[]; } catch { return []; }
  });
  useEffect(() => {
    setOrder(cards.map((_, index) => index));
    setCursor(0);
    setRevealed(false);
  }, [artifactId, cards.length]);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.target instanceof HTMLInputElement) return;
      if (event.key === " " || event.key === "Enter") { event.preventDefault(); setRevealed((value) => !value); }
      if (event.key === "ArrowRight") { setCursor((value) => Math.min(order.length - 1, value + 1)); setRevealed(false); }
      if (event.key === "ArrowLeft") { setCursor((value) => Math.max(0, value - 1)); setRevealed(false); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [order.length]);
  if (!cards.length) return <div className="empty-viewer">Aucune flashcard lisible.</div>;
  const cardIndex = order[Math.min(cursor, order.length - 1)] ?? 0;
  const card = cards[cardIndex];
  const mark = (known: boolean) => {
    const next = known ? review.filter((value) => value !== cardIndex) : [...new Set([...review, cardIndex])];
    setReview(next);
    localStorage.setItem(storageKey, JSON.stringify(next));
    setCursor((value) => Math.min(order.length - 1, value + 1));
    setRevealed(false);
  };
  return (
    <div className="flashcards">
      <button type="button" className={`flashcard${revealed ? " verso" : ""}`} aria-pressed={revealed} onClick={() => setRevealed((value) => !value)}>
        <span className="eyebrow">{revealed ? "VERSO" : "RECTO"}</span>
        <strong>{revealed ? card.back : card.front}</strong>
      </button>
      <div className="pdf-pager">
        <button type="button" onClick={() => { setCursor((value) => Math.max(0, value - 1)); setRevealed(false); }} disabled={cursor <= 0}>Précédente</button>
        <span>{cursor + 1} / {order.length}</span>
        <button type="button" onClick={() => { setCursor((value) => Math.min(order.length - 1, value + 1)); setRevealed(false); }} disabled={cursor >= order.length - 1}>Suivante</button>
      </div>
      <div className="pdf-pager">
        <button type="button" onClick={() => mark(false)}>À revoir</button>
        <button type="button" onClick={() => mark(true)}>Je savais</button>
        <button type="button" onClick={() => { setOrder((current) => [...current].sort(() => Math.random() - 0.5)); setCursor(0); setRevealed(false); }}>Mélanger</button>
        <button type="button" disabled={!review.length} onClick={() => { setOrder(review); setCursor(0); setRevealed(false); }}>Revoir {review.length}</button>
      </div>
      <p className="viewer-hint">Espace pour retourner la carte, flèches pour naviguer.</p>
    </div>
  );
}

function looksLikeMindMap(input: unknown): boolean {
  if (!input || typeof input !== "object") return false;
  const record = input as Record<string, unknown>;
  return Array.isArray(record.children) || Array.isArray(record.nodes) || Boolean(record.mind_map);
}

function allBranchIds(node: MindNodeData, path: string, ids: string[]) {
  if (node.children?.length) ids.push(path);
  node.children?.forEach((child, index) => allBranchIds(child, `${path}.${index}`, ids));
}

function MindMapStage({ root }: { root: MindNodeData }) {
  const [open, setOpen] = useState<Set<string>>(() => {
    const ids: string[] = [];
    allBranchIds(root, "0", ids);
    return new Set(ids);
  });
  const [scale, setScale] = useState(1);
  const [offset, setOffset] = useState({ x: 24, y: 24 });
  const drag = useRef<{ x: number; y: number; ox: number; oy: number } | null>(null);
  const panned = useRef(false);
  const stage = useRef<HTMLDivElement>(null);
  const collapsed = collapsedFromOpen(root, open);
  const placed = layoutMindMap(root, collapsed);
  const width = Math.max(640, ...placed.nodes.map((node) => node.x + node.width + 48));
  const height = Math.max(360, ...placed.nodes.map((node) => node.y + node.height + 36));
  const zoomBy = (delta: number) => setScale((value) => Math.min(32, Math.max(0.2, value + delta)));
  const fitView = () => {
    const element = stage.current;
    if (!element || !width || !height) return;
    const fitted = Math.min(1, Math.min((element.clientWidth - 40) / width, (element.clientHeight - 40) / height));
    setScale(Math.max(0.2, fitted));
    setOffset({ x: 20, y: 20 });
  };
  useLayoutEffect(() => { fitView(); }, [root]);
  useEffect(() => {
    const element = stage.current;
    if (!element) return;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      setScale((value) => Math.min(32, Math.max(0.2, value + (event.deltaY < 0 ? 0.2 : -0.2))));
    };
    element.addEventListener("wheel", onWheel, { passive: false });
    return () => element.removeEventListener("wheel", onWheel);
  }, []);
  return (
    <div className="mind-stage-wrap">
      <div className="stage-toolbar">
        <button type="button" onClick={() => { const ids: string[] = []; allBranchIds(root, "0", ids); setOpen(new Set(ids)); }}>Tout déplier</button>
        <button type="button" onClick={() => setOpen(new Set())}>Tout replier</button>
        <button type="button" onClick={() => zoomBy(0.25)}>Zoom +</button>
        <button type="button" onClick={() => zoomBy(-0.25)}>Zoom −</button>
        <button type="button" onClick={() => fitView()}>Recentrer</button>
      </div>
      <div
        ref={stage}
        className="mind-stage"
        onPointerDown={(event) => {
          if (event.button !== 0) return;
          panned.current = false;
          drag.current = { x: event.clientX, y: event.clientY, ox: offset.x, oy: offset.y };
        }}
        onPointerMove={(event) => {
          if (!drag.current) return;
          if (Math.hypot(event.clientX - drag.current.x, event.clientY - drag.current.y) <= 5) return;
          panned.current = true;
          if (!event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.setPointerCapture(event.pointerId);
          setOffset({ x: drag.current.ox + event.clientX - drag.current.x, y: drag.current.oy + event.clientY - drag.current.y });
        }}
        onPointerUp={() => { drag.current = null; }}
      >
        <svg width={width * scale} height={height * scale} viewBox={`0 0 ${width} ${height}`} style={{ transform: `translate(${offset.x}px, ${offset.y}px)` }}>
          {placed.edges.map((edge) => <path key={edge.id} d={edge.d} className="mind-edge" />)}
          {placed.nodes.map((node) => {
            const folded = node.hasChildren && !open.has(node.id);
            return (
              <g
                key={node.id}
                className={node.hasChildren ? "mind-branch" : undefined}
                transform={`translate(${node.x} ${node.y})`}
                role={node.hasChildren ? "button" : undefined}
                tabIndex={node.hasChildren ? 0 : undefined}
                aria-expanded={node.hasChildren ? open.has(node.id) : undefined}
                aria-label={node.hasChildren ? `${folded ? "Déplier" : "Replier"} ${node.name}` : node.name}
                onKeyDown={(event) => {
                  if (!node.hasChildren || (event.key !== "Enter" && event.key !== " ")) return;
                  event.preventDefault();
                  setOpen((current) => {
                    const next = new Set(current);
                    if (next.has(node.id)) next.delete(node.id); else next.add(node.id);
                    return next;
                  });
                }}
                onClick={() => {
                  if (!node.hasChildren || panned.current) return;
                  setOpen((current) => {
                    const next = new Set(current);
                    if (next.has(node.id)) next.delete(node.id); else next.add(node.id);
                    return next;
                  });
                }}
              >
                <title>{node.name}</title>
                <rect width={node.width} height={node.height} rx={10} className={node.depth === 0 ? "mind-root" : folded ? "mind-node folded" : "mind-node"} />
                <foreignObject x={10} y={6} width={Math.max(40, node.width - 18)} height={Math.max(28, node.height - 10)}>
                  <div className="mind-label">{node.hasChildren ? `${open.has(node.id) ? "▾" : "▸"} ` : ""}{node.name}{folded ? ` · ${node.childCount}` : ""}</div>
                </foreignObject>
              </g>
            );
          })}
        </svg>
      </div>
      <p className="viewer-hint">Cliquez un nœud pour le plier ou le déplier. Tout déplier et Tout replier agissent sur la carte entière. Molette pour zoomer, glisser pour déplacer.</p>
    </div>
  );
}

function collapsedFromOpen(root: MindNodeData, open: Set<string>): Set<string> {
  const collapsed = new Set<string>();
  const walk = (node: MindNodeData, path: string) => {
    if (node.children?.length && !open.has(path)) collapsed.add(path);
    node.children?.forEach((child, index) => walk(child, `${path}.${index}`));
  };
  walk(root, "0");
  return collapsed;
}

function mindBox(name: string, hasChildren: boolean) {
  const width = Math.min(250, Math.max(132, name.length * 8.1 + (hasChildren ? 56 : 28)));
  const chars = Math.max(8, Math.floor((width - 24) / 7.5));
  const lines = Math.max(1, Math.ceil((name.length + (hasChildren ? 2 : 0)) / chars));
  return { width, height: Math.max(44, 12 + lines * 18) };
}

function layoutMindMap(root: MindNodeData, collapsed: Set<string>) {
  const nodes: { id: string; name: string; x: number; y: number; width: number; height: number; depth: number; hasChildren: boolean; childCount: number }[] = [];
  const edges: { id: string; d: string }[] = [];
  const walk = (node: MindNodeData, depth: number, path: string, top: number, originX: number): number => {
    const id = path;
    const children = collapsed.has(id) ? [] : node.children ?? [];
    const box = mindBox(node.name, Boolean(node.children?.length));
    const width = box.width;
    const nodeHeight = box.height;
    let cursor = top;
    const childCenters: number[] = [];
    for (const [index, child] of children.entries()) {
      const childTop = cursor;
      const height = walk(child, depth + 1, `${path}.${index}`, childTop, originX + width + 56);
      childCenters.push(childTop + height / 2);
      cursor += height + 12;
    }
    const subtree = children.length ? cursor - top - 12 : nodeHeight + 8;
    const y = children.length ? (childCenters[0] + childCenters[childCenters.length - 1]) / 2 - nodeHeight / 2 : top;
    const x = originX;
    nodes.push({ id, name: node.name, x, y, width, height: nodeHeight, depth, hasChildren: Boolean(node.children?.length), childCount: node.children?.length ?? 0 });
    children.forEach((_, index) => {
      const child = nodes.find((item) => item.id === `${path}.${index}`);
      if (!child) return;
      const startX = x + width;
      const startY = y + nodeHeight / 2;
      const endX = child.x;
      const endY = child.y + child.height / 2;
      const mid = (startX + endX) / 2;
      edges.push({ id: `${id}-${child.id}`, d: `M ${startX} ${startY} C ${mid} ${startY}, ${mid} ${endY}, ${endX} ${endY}` });
    });
    return Math.max(48, subtree);
  };
  walk(root, 0, "0", 0, 0);
  return { nodes, edges };
}

function FileViewer({ url, path, mime, title, artifactId }: { url: string; path: string; mime: string; title: string; artifactId: string }) {
  const [kind, setKind] = useState<SniffedKind | null>(null);
  const [text, setText] = useState("");
  useEffect(() => {
    setKind(null);
    void fetch(url).then((response) => response.arrayBuffer()).then((buffer) => {
      const bytes = new Uint8Array(buffer);
      const detected = sniffBytes(bytes, path, mime);
      setKind(detected);
      if (detected === "json" || detected === "csv" || detected === "markdown" || detected === "text") {
        setText(new TextDecoder().decode(bytes));
      }
    }).catch(() => setKind("binary"));
  }, [url, path, mime]);
  if (!kind) return <div className="empty-viewer">Chargement…</div>;
  if (kind === "image") return <ImageStage url={url} title={title} />;
  if (kind === "pdf") return <SlideStage url={url} title={title} />;
  if (kind === "audio") return <MediaPlayer url={url} kind="audio" title={title} />;
  if (kind === "video") return <MediaPlayer url={url} kind="video" title={title} />;
  if (kind === "markdown") return <article className="markdown-viewer" dangerouslySetInnerHTML={{ __html: renderMarkdown(text) }} />;
  if (kind === "csv") return <CsvText text={text} />;
  if (kind === "json") {
    try {
      const data = JSON.parse(text) as unknown;
      const mind = parseMindMap(data);
      if (mind && (mind.children?.length || looksLikeMindMap(data))) return <MindMapStage root={mind} />;
      if (parseQuiz(data).length) return <QuizView data={data} />;
      if (parseFlashcards(data).length) return <FlashcardView data={data} artifactId={artifactId} />;
      return <pre className="text-viewer">{JSON.stringify(data, null, 2)}</pre>;
    } catch {
      return <pre className="text-viewer">{text}</pre>;
    }
  }
  if (kind === "text") return <pre className="text-viewer">{text}</pre>;
  return <div className="empty-viewer">Ce fichier est conservé hors ligne. <a className="download-link" href={url} download>Télécharger {title}</a></div>;
}

function CsvText({ text }: { text: string }) {
  const rows = parseCsv(text);
  const header = rows[0] ?? [];
  return (
    <div className="table-wrap">
      <table>
        <thead><tr>{header.map((cell, index) => <th key={index}>{cell}</th>)}</tr></thead>
        <tbody>{rows.slice(1).map((row, index) => <tr key={index}>{row.map((cell, cellIndex) => <td key={cellIndex}>{cell}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}
