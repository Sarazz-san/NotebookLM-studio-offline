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

function cardFrom(item: unknown): Card | null {
  const record = asRecord(item);
  if (!record) return null;
  const front = String(record.front ?? record.question ?? record.f ?? "");
  const back = String(record.back ?? record.answer ?? record.b ?? "");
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
  const record = asRecord(input);
  if (!record) return null;
  if (record.mind_map) return parseMindMap(record.mind_map);
  const name = String(record.name ?? record.title ?? record.label ?? "Racine");
  const children = Array.isArray(record.children) ? record.children.map(parseMindMap).filter((node): node is MindNode => node !== null) : [];
  return { name, ...(children.length ? { children } : {}) };
}
