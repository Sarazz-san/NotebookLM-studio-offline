import { describe, expect, it } from "vitest";
import { parseCsv, parseFlashcards, parseMindMap, parseQuiz } from "./parsers";
describe("parseurs tolérants", () => {
  it("parse CSV", () => expect(parseCsv("a,b\n1,2")).toEqual([["a", "b"], ["1", "2"]]));
  it("parse quiz et flashcards", () => { expect(parseQuiz([{ question: "Q", options: ["A"] }])[0].question).toBe("Q"); expect(parseFlashcards([{ front: "A", back: "B" }])[0].back).toBe("B"); });
  it("parse mind map", () => expect(parseMindMap({ title: "Root", children: [{ name: "Child" }] })?.children?.[0].name).toBe("Child"));
});
