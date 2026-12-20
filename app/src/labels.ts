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
  "fantasy-map": "Carte",
  file: "Fichier",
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
  "fantasy-map": "⌖",
  file: "⇩",
};

export function formatSize(size?: number | null): string {
  if (!size) return "";
  if (size < 1024) return ` · ${size} o`;
  if (size < 1024 * 1024) return ` · ${Math.round(size / 1024)} Ko`;
  return ` · ${(size / (1024 * 1024)).toFixed(1)} Mo`;
}

export function fileUrl(path: string): string {
  return `/library/${path.split("/").map(encodeURIComponent).join("/")}`;
}
