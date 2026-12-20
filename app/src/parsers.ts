export function parseCsv(input: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;
  const text = input.replace(/^\uFEFF/, "");
  for (let index = 0; index < text.length; index += 1) {
    const char = text[index];
    if (quoted) {
      if (char === '"' && text[index + 1] === '"') {
        cell += '"';
        index += 1;
      } else if (char === '"') {
        quoted = false;
      } else {
        cell += char;
      }
      continue;
    }
    if (char === '"') quoted = true;
    else if (char === ",") {
      row.push(cell.trim());
      cell = "";
    } else if (char === "\n") {
      row.push(cell.trim());
      if (row.some((value) => value !== "")) rows.push(row);
      row = [];
      cell = "";
    } else if (char !== "\r") {
      cell += char;
    }
  }
  if (cell !== "" || row.length) {
    row.push(cell.trim());
    if (row.some((value) => value !== "")) rows.push(row);
  }
  return rows;
}

export interface Card { front: string; back: string; }

function asRecord(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null;
}

function readableText(value: unknown): string {
  if (value == null) return "";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) {
    return value.map(readableText).filter((part) => part !== "").join("\n");
  }
  const record = asRecord(value);
  if (!record) return "";
  if (record.flashcardContentBlock != null) return readableText(record.flashcardContentBlock);
  if (record.content != null) return readableText(record.content);
  if (record.text != null) return readableText(record.text);
  if (typeof record.alt === "string" && record.alt) return record.alt;
  if (record.label != null) return readableText(record.label);
  return "";
}

function cardFrom(item: unknown): Card | null {
  const record = asRecord(item);
  if (!record) return null;
  const front = readableText(record.front ?? record.question ?? record.f ?? "");
  const back = readableText(record.back ?? record.answer ?? record.b ?? "");
  if (!front && !back) return null;
  return { front, back };
}

export function parseFlashcards(input: unknown): Card[] {
  if (Array.isArray(input)) return input.flatMap((item) => {
    const card = cardFrom(item);
    return card ? [card] : [];
  });
  const record = asRecord(input);
  if (record && Array.isArray(record.cards)) return parseFlashcards(record.cards);
  if (record && Array.isArray(record.flashcards)) return parseFlashcards(record.flashcards);
  return [];
}

export interface QuizQuestion { question: string; options: string[]; answer?: string; hint?: string; explanation?: string; }

function quizFrom(item: unknown): QuizQuestion | null {
  const record = asRecord(item);
  if (!record) return null;
  const question = String(record.question ?? record.text ?? "");
  const rawOptions = Array.isArray(record.options) ? record.options : Array.isArray(record.answerOptions) ? record.answerOptions : [];
  const options = rawOptions.map((option) => {
    const optionRecord = asRecord(option);
    return optionRecord ? String(optionRecord.text ?? optionRecord.label ?? "") : String(option);
  }).filter(Boolean);
  const correct = rawOptions.map(asRecord).find((option) => option?.isCorrect === true);
  const answer = correct ? String(correct.text ?? correct.label ?? "") : String(record.answer ?? "");
  if (!question && !options.length) return null;
  const explanation = record.explanation ?? record.rationale ?? record.feedback;
  return {
    question,
    options,
    answer: answer || undefined,
    hint: record.hint ? String(record.hint) : undefined,
    explanation: explanation ? String(explanation) : undefined,
  };
}

export function parseQuiz(input: unknown): QuizQuestion[] {
  if (Array.isArray(input)) return input.flatMap((item) => {
    const question = quizFrom(item);
    return question ? [question] : [];
  });
  const record = asRecord(input);
  if (record && Array.isArray(record.questions)) return parseQuiz(record.questions);
  if (record && Array.isArray(record.quiz)) return parseQuiz(record.quiz);
  return [];
}

export interface MindNode { name: string; children?: MindNode[]; }

export function parseMindMap(input: unknown): MindNode | null {
  if (typeof input === "string") {
    try { return parseMindMap(JSON.parse(input) as unknown); } catch { return null; }
  }
  if (Array.isArray(input)) {
    const children = input.map(parseMindMap).filter((node): node is MindNode => node !== null);
    return children.length ? { name: "Racine", children } : null;
  }
  const record = asRecord(input);
  if (!record) return null;
  for (const key of ["mind_map", "tree", "root", "data"]) {
    if (record[key] && record[key] !== input) {
      const nested = parseMindMap(record[key]);
      if (nested && (nested.children?.length || nested.name !== "Racine")) return nested;
    }
  }
  const rawChildren = childList(record);
  if (rawChildren && isFlatForest(rawChildren)) return forestFromFlat(record, rawChildren);
  const name = nodeName(record);
  const children = (rawChildren ?? []).map(parseMindMap).filter((node): node is MindNode => node !== null);
  if (!name && !children.length) return null;
  return { name: name || "Racine", ...(children.length ? { children } : {}) };
}

function childList(record: Record<string, unknown>): unknown[] | null {
  if (Array.isArray(record.children)) return record.children;
  if (Array.isArray(record.nodes)) return record.nodes;
  return null;
}

function nodeName(record: Record<string, unknown>): string {
  const value = record.name ?? record.title ?? record.label ?? record.text;
  return value == null ? "" : String(value);
}

function isFlatForest(nodes: unknown[]): boolean {
  return nodes.some((item) => {
    const record = asRecord(item);
    if (!record) return false;
    const parent = record.parent ?? record.parentId ?? record.parent_id;
    return parent != null && parent !== "" && !Array.isArray(record.children) && !Array.isArray(record.nodes);
  });
}

function forestFromFlat(root: Record<string, unknown>, nodes: unknown[]): MindNode | null {
  const items = nodes.map(asRecord).filter((item): item is Record<string, unknown> => item !== null);
  if (!items.length) return null;
  const byId = new Map<string, MindNode>();
  const parents = new Map<string, string>();
  items.forEach((item, index) => {
    const id = String(item.id ?? item.key ?? index);
    byId.set(id, { name: nodeName(item) || "Nœud" });
    const parent = item.parent ?? item.parentId ?? item.parent_id;
    if (parent != null && parent !== "") parents.set(id, String(parent));
  });
  const roots: MindNode[] = [];
  for (const [id, node] of byId) {
    const parent = parents.get(id);
    const host = parent ? byId.get(parent) : undefined;
    if (!host) {
      roots.push(node);
      continue;
    }
    host.children = [...(host.children ?? []), node];
  }
  if (roots.length === 1 && !nodeName(root)) return roots[0];
  return { name: nodeName(root) || "Racine", children: roots };
}
