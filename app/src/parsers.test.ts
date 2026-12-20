import { describe, expect, it } from "vitest";
import { parseCsv, parseFlashcards, parseMindMap, parseQuiz } from "./parsers";
import { renderMarkdown } from "./markdown";
import { sniffBytes } from "./sniff";

describe("parseurs", () => {
  it("parse un CSV avec virgules citées", () => {
    expect(parseCsv('nom,note\n"Ada, L.",12')).toEqual([["nom", "note"], ["Ada, L.", "12"]]);
  });

  it("parse les formes tableau déjà connues", () => {
    expect(parseQuiz([{ question: "Q", options: ["A"] }])[0].question).toBe("Q");
    expect(parseFlashcards([{ front: "A", back: "B" }])[0].back).toBe("B");
  });

  it("parse le JSON produit par notebooklm-py", () => {
    const quiz = parseQuiz({
      title: "Quiz",
      questions: [{ question: "Capitale ?", answerOptions: [{ text: "Paris", isCorrect: true }, { text: "Lyon", isCorrect: false }], hint: "France" }],
    });
    expect(quiz).toEqual([{ question: "Capitale ?", options: ["Paris", "Lyon"], answer: "Paris", hint: "France" }]);
    expect(parseFlashcards({ title: "Cartes", cards: [{ front: "Recto", back: "Verso" }] })).toEqual([{ front: "Recto", back: "Verso" }]);
  });

  it("parse une mind map name/children", () => {
    expect(parseMindMap({ title: "Root", children: [{ name: "Child" }] })?.children?.[0].name).toBe("Child");
  });

  it("parse une mind map nodes, y compris une liste plate", () => {
    expect(parseMindMap({ name: "Root", nodes: [{ name: "Branche", nodes: [{ label: "Feuille" }] }] })?.children?.[0].children?.[0].name).toBe("Feuille");
    const flat = parseMindMap({
      name: "Carte",
      nodes: [
        { id: "a", name: "Racine réelle" },
        { id: "b", name: "Enfant", parent: "a" },
      ],
    });
    expect(flat?.children?.[0].name).toBe("Racine réelle");
    expect(flat?.children?.[0].children?.[0].name).toBe("Enfant");
  });

  it("rend le markdown et retire le HTML actif", () => {
    const html = renderMarkdown("# Titre\n\n<script>alert(1)</script>\n\n**gras**");
    expect(html).toContain("<h1>Titre</h1>");
    expect(html).toContain("<strong>gras</strong>");
    expect(html).not.toContain("script");
  });

  it("garde une image de rapport et retire une source active", () => {
    const html = renderMarkdown("![schéma](https://example.test/schema.png)\n\n![x](javascript:alert(1))");
    expect(html).toContain("https://example.test/schema.png");
    expect(html).not.toContain("javascript:");
  });

  it("reconnaît un PDF et une image même sans extension utile", () => {
    expect(sniffBytes(new Uint8Array([0x25, 0x50, 0x44, 0x46]), "export.bin")).toBe("pdf");
    expect(sniffBytes(new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0, 0, 0, 0]), "carte.bin")).toBe("image");
  });
});
