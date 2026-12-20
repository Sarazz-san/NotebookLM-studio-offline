export function parseCsv(input: string): string[][] { return input.trim() ? input.trim().split(/\r?\n/).map(row => row.split(",").map(cell => cell.trim().replace(/^"|"$/g, ""))) : []; }
export function parseMarkdown(input: string): string { return input; }
export interface Card { front: string; back: string; }
export function parseFlashcards(input: unknown): Card[] {
  if (Array.isArray(input)) return input.flatMap((item) => typeof item === "object" && item !== null ? [{ front: String((item as Record<string, unknown>).front ?? (item as Record<string, unknown>).question ?? ""), back: String((item as Record<string, unknown>).back ?? (item as Record<string, unknown>).answer ?? "") }] : []);
  return [];
}
export interface QuizQuestion { question: string; options: string[]; answer?: string; }
export function parseQuiz(input: unknown): QuizQuestion[] {
  if (!Array.isArray(input)) return [];
  return input.flatMap(item => typeof item === "object" && item !== null ? [{ question: String((item as Record<string, unknown>).question ?? (item as Record<string, unknown>).text ?? ""), options: Array.isArray((item as Record<string, unknown>).options) ? ((item as Record<string, unknown>).options as unknown[]).map(String) : [], answer: String((item as Record<string, unknown>).answer ?? "") }] : []);
}
export interface MindNode { name: string; children?: MindNode[]; }
export function parseMindMap(input: unknown): MindNode | null {
  if (!input || typeof input !== "object") return null;
  const value = input as Record<string, unknown>;
  const name = String(value.name ?? value.title ?? value.label ?? "Racine");
  const children = Array.isArray(value.children) ? value.children.map(parseMindMap).filter((x): x is MindNode => x !== null) : [];
  return { name, ...(children.length ? { children } : {}) };
}
