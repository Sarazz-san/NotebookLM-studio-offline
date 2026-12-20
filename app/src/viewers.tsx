import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type WheelEvent as ReactWheelEvent } from "react";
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
  const [choice, setChoice] = useState("");
  const [checked, setChecked] = useState(false);
  const [hint, setHint] = useState(false);
  const [score, setScore] = useState(0);
  const [done, setDone] = useState(false);
  if (!questions.length) return <div className="empty-viewer">Aucune question lisible dans ce quiz.</div>;
  if (done) {
    return (
      <div className="quiz study">
        <p className="quiz-score">{score} / {questions.length} bonnes réponses</p>
        <button type="button" className="refresh" onClick={() => { setIndex(0); setChoice(""); setChecked(false); setHint(false); setScore(0); setDone(false); }}>Recommencer</button>
      </div>
    );
  }
  const question = questions[index];
  const correct = Boolean(question.answer && choice === question.answer);
  return (
    <div className="quiz study">
      <p className="viewer-hint">Question {index + 1} / {questions.length}</p>
      <article>
        <b>{question.question}</b>
        {question.options.map((option) => {
          const selected = choice === option;
          const state = checked && question.answer ? (option === question.answer ? "correct" : selected ? "wrong" : "") : "";
          return (
            <label key={option} className={state}>
              <input type="radio" name="quiz-choice" checked={selected} disabled={checked} onChange={() => setChoice(option)} />
              {option}
            </label>
          );
        })}
        {question.hint && !checked && <button type="button" className="open-button" onClick={() => setHint(true)}>Voir l’indice</button>}
        {hint && question.hint && <small>{question.hint}</small>}
        {checked && question.explanation && <small>{question.explanation}</small>}
      </article>
      {!checked
        ? <button type="button" className="refresh" disabled={!choice} onClick={() => { setChecked(true); if (correct) setScore((value) => value + 1); }}>Vérifier</button>
        : <button type="button" className="refresh" onClick={() => {
          if (index >= questions.length - 1) setDone(true);
          else { setIndex((value) => value + 1); setChoice(""); setChecked(false); setHint(false); }
        }}>{index >= questions.length - 1 ? "Voir le score" : "Question suivante"}</button>}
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
      if (event.key === "ArrowRight") setCursor((value) => Math.min(order.length - 1, value + 1));
      if (event.key === "ArrowLeft") setCursor((value) => Math.max(0, value - 1));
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
      <button type="button" className="flashcard" onClick={() => setRevealed((value) => !value)}>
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

function collectBranchIds(node: MindNodeData, path: string, depth: number, open: Set<string>) {
  if (node.children?.length && depth < 1) open.add(path);
  node.children?.forEach((child, index) => collectBranchIds(child, `${path}.${index}`, depth + 1, open));
}

function allBranchIds(node: MindNodeData, path: string, ids: string[]) {
  if (node.children?.length) ids.push(path);
  node.children?.forEach((child, index) => allBranchIds(child, `${path}.${index}`, ids));
}

function MindMapStage({ root }: { root: MindNodeData }) {
  const [mode, setMode] = useState<"tree" | "diagram">("tree");
  const [open, setOpen] = useState<Set<string>>(() => {
    const initial = new Set<string>();
    collectBranchIds(root, "0", 0, initial);
    return initial;
  });
  const [diagramOpen, setDiagramOpen] = useState<Set<string>>(() => {
    const ids: string[] = [];
    allBranchIds(root, "0", ids);
    return new Set(ids);
  });
  const [font, setFont] = useState(16);
  const [scale, setScale] = useState(1);
  const [offset, setOffset] = useState({ x: 24, y: 24 });
  const drag = useRef<{ x: number; y: number; ox: number; oy: number } | null>(null);
  const stage = useRef<HTMLDivElement>(null);
  const visible = mode === "diagram" ? diagramOpen : open;
  const collapsed = collapsedFromOpen(root, visible);
  const placed = layoutMindMap(root, collapsed);
  const width = Math.max(640, ...placed.nodes.map((node) => node.x + node.width + 48));
  const height = Math.max(360, ...placed.nodes.map((node) => node.y + 64));
  const toggleSet = (setter: typeof setOpen, id: string) => setter((current) => {
    const next = new Set(current);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });
  const zoomBy = (delta: number) => setScale((value) => Math.min(32, Math.max(0.2, value + delta)));
  useEffect(() => {
    const element = stage.current;
    if (!element || mode !== "diagram") return;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      setScale((value) => Math.min(32, Math.max(0.2, value + (event.deltaY < 0 ? 0.2 : -0.2))));
    };
    element.addEventListener("wheel", onWheel, { passive: false });
    return () => element.removeEventListener("wheel", onWheel);
  }, [mode]);
  return (
    <div className="mind-stage-wrap">
      <div className="stage-toolbar">
        <button type="button" aria-pressed={mode === "tree"} onClick={() => setMode("tree")}>Arbre</button>
        <button type="button" aria-pressed={mode === "diagram"} onClick={() => setMode("diagram")}>Diagramme</button>
        <button type="button" onClick={() => { const ids: string[] = []; allBranchIds(root, "0", ids); setOpen(new Set(ids)); setDiagramOpen(new Set(ids)); }}>Tout déplier</button>
        <button type="button" onClick={() => { setOpen(new Set()); setDiagramOpen(new Set()); }}>Tout replier</button>
        {mode === "tree" ? (
          <>
            <button type="button" onClick={() => setFont((value) => Math.min(36, value + 2))}>Texte +</button>
            <button type="button" onClick={() => setFont((value) => Math.max(12, value - 2))}>Texte −</button>
          </>
        ) : (
          <>
            <button type="button" onClick={() => zoomBy(0.25)}>Zoom +</button>
            <button type="button" onClick={() => zoomBy(-0.25)}>Zoom −</button>
            <button type="button" onClick={() => { setScale(1); setOffset({ x: 24, y: 24 }); }}>Recentrer</button>
          </>
        )}
      </div>
      {mode === "tree" ? (
        <div className="mind-tree-stage" style={{ fontSize: font }}>
          <ul className="mind-tree">
            <MindBranch node={root} path="0" open={open} onToggle={(id) => toggleSet(setOpen, id)} />
          </ul>
        </div>
      ) : (
        <div
          ref={stage}
          className="mind-stage"
          onPointerDown={(event) => { drag.current = { x: event.clientX, y: event.clientY, ox: offset.x, oy: offset.y }; event.currentTarget.setPointerCapture(event.pointerId); }}
          onPointerMove={(event) => { if (drag.current) setOffset({ x: drag.current.ox + event.clientX - drag.current.x, y: drag.current.oy + event.clientY - drag.current.y }); }}
          onPointerUp={() => { drag.current = null; }}
        >
          <svg width={width * scale} height={height * scale} viewBox={`0 0 ${width} ${height}`} style={{ transform: `translate(${offset.x}px, ${offset.y}px)` }}>
            {placed.edges.map((edge) => <path key={edge.id} d={edge.d} className="mind-edge" />)}
            {placed.nodes.map((node) => (
              <g key={node.id} transform={`translate(${node.x} ${node.y})`} onClick={() => { if (node.hasChildren) toggleSet(setDiagramOpen, node.id); }}>
                <rect width={node.width} height={44} rx={10} className={node.depth === 0 ? "mind-root" : "mind-node"} />
                <text x={12} y={28}>{node.hasChildren ? `${diagramOpen.has(node.id) ? "▾" : "▸"} ` : ""}{node.name}</text>
              </g>
            ))}
          </svg>
        </div>
      )}
      <p className="viewer-hint">{mode === "tree" ? "Ouvrez ou fermez chaque branche. Tout déplier affiche l’arbre entier." : "Glissez pour déplacer, molette pour zoomer, cliquez un nœud pour le déplier ou le replier."}</p>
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

function MindBranch({ node, path, open, onToggle }: { node: MindNodeData; path: string; open: Set<string>; onToggle: (id: string) => void }) {
  const hasChildren = Boolean(node.children?.length);
  const expanded = open.has(path);
  return (
    <li>
      <div className="mind-row">
        {hasChildren
          ? <button type="button" className="mind-toggle" aria-expanded={expanded} aria-label={expanded ? `Replier ${node.name}` : `Déplier ${node.name}`} onClick={() => onToggle(path)}>{expanded ? "▾" : "▸"}</button>
          : <span className="mind-toggle mind-leaf" aria-hidden="true">•</span>}
        <span>{node.name}</span>
      </div>
      {hasChildren && expanded && (
        <ul>
          {node.children?.map((child, index) => <MindBranch key={`${path}.${index}`} node={child} path={`${path}.${index}`} open={open} onToggle={onToggle} />)}
        </ul>
      )}
    </li>
  );
}

function layoutMindMap(root: MindNodeData, collapsed: Set<string>) {
  const nodes: { id: string; name: string; x: number; y: number; width: number; depth: number; hasChildren: boolean }[] = [];
  const edges: { id: string; d: string }[] = [];
  const walk = (node: MindNodeData, depth: number, path: string, top: number): number => {
    const id = path;
    const children = collapsed.has(id) ? [] : node.children ?? [];
    const width = Math.min(420, Math.max(140, node.name.length * 8 + 36));
    let cursor = top;
    const childCenters: number[] = [];
    for (const [index, child] of children.entries()) {
      const childTop = cursor;
      const height = walk(child, depth + 1, `${path}.${index}`, childTop);
      childCenters.push(childTop + height / 2);
      cursor += height + 12;
    }
    const subtree = children.length ? cursor - top - 12 : 48;
    const y = children.length ? (childCenters[0] + childCenters[childCenters.length - 1]) / 2 - 18 : top;
    const x = depth * 220;
    nodes.push({ id, name: node.name, x, y, width, depth, hasChildren: Boolean(node.children?.length) });
    children.forEach((_, index) => {
      const child = nodes.find((item) => item.id === `${path}.${index}`);
      if (!child) return;
      const startX = x + width;
      const startY = y + 18;
      const endX = child.x;
      const endY = child.y + 18;
      const mid = (startX + endX) / 2;
      edges.push({ id: `${id}-${child.id}`, d: `M ${startX} ${startY} C ${mid} ${startY}, ${mid} ${endY}, ${endX} ${endY}` });
    });
    return Math.max(48, subtree);
  };
  walk(root, 0, "0", 0);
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
