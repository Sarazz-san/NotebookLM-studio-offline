import { useEffect, useRef, useState } from "react";
import * as pdfjsLib from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import { renderMarkdown } from "./markdown";
import { parseCsv, parseFlashcards, parseMindMap, parseQuiz, type MindNode as MindNodeData } from "./parsers";
import { fileUrl, labels } from "./labels";
import type { Artifact } from "./types";

pdfjsLib.GlobalWorkerOptions.workerSrc = workerUrl;

export function Viewer({ artifact }: { artifact: Artifact }) {
  const file = artifact.files?.[0];
  if (!file) return <div className="empty-viewer">Cet artefact n’est pas encore disponible hors ligne.</div>;
  const url = fileUrl(file.path);
  if (artifact.type === "audio") return <audio className="media" controls src={url} />;
  if (artifact.type === "video") return <video className="media" controls src={url} />;
  if (artifact.type === "infographic") return <img className="art-image" src={url} alt={artifact.title} />;
  if (artifact.type === "report") return <ReportViewer url={url} />;
  if (artifact.type === "data-table") return <CsvViewer url={url} />;
  if (artifact.type === "quiz" || artifact.type === "flashcards" || artifact.type === "mind-map") {
    return <JsonViewer url={url} type={artifact.type} />;
  }
  if (artifact.type === "slide-deck") return <PdfViewer url={url} title={artifact.title} />;
  return <a className="download-link" href={url} download>Télécharger le fichier</a>;
}

function PdfViewer({ url, title }: { url: string; title: string }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(0);
  const [error, setError] = useState(false);

  useEffect(() => { setPage(1); }, [url]);

  useEffect(() => {
    let cancelled = false;
    setError(false);
    void pdfjsLib.getDocument({ url }).promise.then(async (doc) => {
      if (cancelled) return;
      setPages(doc.numPages);
      const current = Math.min(page, doc.numPages);
      const pdfPage = await doc.getPage(current);
      if (cancelled || !canvas.current) return;
      const viewport = pdfPage.getViewport({ scale: 1.35 });
      canvas.current.width = viewport.width;
      canvas.current.height = viewport.height;
      await pdfPage.render({ canvas: canvas.current, canvasContext: canvas.current.getContext("2d")!, viewport }).promise;
    }).catch(() => setError(true));
    return () => { cancelled = true; };
  }, [url, page]);

  if (error) return <div className="empty-viewer">Impossible d’afficher ce PDF. <a href={url} download>Télécharger le fichier</a></div>;
  return (
    <div className="pdf-viewer">
      <canvas className="pdf-canvas" ref={canvas} aria-label={title} />
      <div className="pdf-pager">
        <button type="button" onClick={() => setPage((value) => Math.max(1, value - 1))} disabled={page <= 1}>Page précédente</button>
        <span>{pages ? `${page} / ${pages}` : "Chargement…"}</span>
        <button type="button" onClick={() => setPage((value) => Math.min(pages || value, value + 1))} disabled={!pages || page >= pages}>Page suivante</button>
      </div>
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
  useEffect(() => {
    setRows(null);
    setError("");
    void fetch(url).then((response) => response.text()).then((text) => setRows(parseCsv(text))).catch(() => setError("Tableau illisible."));
  }, [url]);
  if (error) return <div className="empty-viewer">{error}</div>;
  if (!rows) return <div className="empty-viewer">Chargement…</div>;
  return (
    <div className="table-wrap">
      <table>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index}>{row.map((cell, cellIndex) => index === 0 ? <th key={cellIndex}>{cell}</th> : <td key={cellIndex}>{cell}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function JsonViewer({ url, type }: { url: string; type: Artifact["type"] }) {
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
    return root ? <ul className="mind-tree"><MindBranch node={root} /></ul> : <div className="empty-viewer">Format mind map inattendu.</div>;
  }
  if (type === "quiz") return <QuizView data={data} />;
  return <FlashcardView data={data} />;
}

function QuizView({ data }: { data: unknown }) {
  const questions = parseQuiz(data);
  const [choices, setChoices] = useState<Record<number, string>>({});
  const [checked, setChecked] = useState(false);
  if (!questions.length) return <div className="empty-viewer">Aucune question lisible dans ce quiz.</div>;
  const score = questions.filter((question, index) => question.answer && choices[index] === question.answer).length;
  return (
    <div className="quiz">
      {questions.map((question, index) => (
        <article key={index}>
          <b>{question.question}</b>
          {question.options.map((option) => {
            const selected = choices[index] === option;
            const state = checked && question.answer ? (option === question.answer ? "correct" : selected ? "wrong" : "") : "";
            return (
              <label key={option} className={state}>
                <input type="radio" name={`q-${index}`} checked={selected} onChange={() => { setChecked(false); setChoices((current) => ({ ...current, [index]: option })); }} />
                {option}
              </label>
            );
          })}
          {checked && question.hint && <small>{question.hint}</small>}
        </article>
      ))}
      <button type="button" className="refresh" onClick={() => setChecked(true)} disabled={Object.keys(choices).length < questions.length}>Vérifier les réponses</button>
      {checked && <p className="quiz-score">{score} / {questions.length} bonnes réponses</p>}
    </div>
  );
}

function FlashcardView({ data }: { data: unknown }) {
  const cards = parseFlashcards(data);
  const [index, setIndex] = useState(0);
  const [revealed, setRevealed] = useState(false);
  if (!cards.length) return <div className="empty-viewer">Aucune flashcard lisible.</div>;
  const card = cards[Math.min(index, cards.length - 1)];
  return (
    <div className="flashcards">
      <button type="button" className="flashcard" onClick={() => setRevealed((value) => !value)}>
        <span className="eyebrow">{revealed ? "VERSO" : "RECTO"}</span>
        <strong>{revealed ? card.back : card.front}</strong>
      </button>
      <div className="pdf-pager">
        <button type="button" onClick={() => { setIndex((value) => Math.max(0, value - 1)); setRevealed(false); }} disabled={index <= 0}>Précédente</button>
        <span>{index + 1} / {cards.length}</span>
        <button type="button" onClick={() => { setIndex((value) => Math.min(cards.length - 1, value + 1)); setRevealed(false); }} disabled={index >= cards.length - 1}>Suivante</button>
      </div>
    </div>
  );
}

function MindBranch({ node }: { node: MindNodeData }) {
  return (
    <li>
      <span>{node.name}</span>
      {node.children?.length ? <ul>{node.children.map((child, index) => <MindBranch key={index} node={child} />)}</ul> : null}
    </li>
  );
}
