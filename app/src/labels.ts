export const labels: Record<string, string> = {
  audio: "Audio",
  video: "Vidéo",
  "slide-deck": "Slides",
  infographic: "Infographie",
  "mind-map": "Mind map",
  quiz: "Quiz",
  flashcards: "Flashcards",
  "data-table": "Tableau",
  report: "Rapport",
};

export const icons: Record<string, string> = {
  audio: "◉",
  video: "▶",
  "slide-deck": "▤",
  infographic: "▧",
  "mind-map": "⌘",
  quiz: "?",
  flashcards: "◇",
  "data-table": "⊞",
  report: "☷",
};

export function fileUrl(path: string): string {
  return `/library/${path.split("/").map(encodeURIComponent).join("/")}`;
}
