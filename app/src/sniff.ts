export type SniffedKind = "pdf" | "image" | "audio" | "video" | "json" | "csv" | "markdown" | "text" | "binary";

export function sniffBytes(bytes: Uint8Array, path = "", mime = ""): SniffedKind {
  const lower = path.toLowerCase();
  const type = mime.toLowerCase();
  if (bytes.length >= 4 && bytes[0] === 0x25 && bytes[1] === 0x50 && bytes[2] === 0x44 && bytes[3] === 0x46) return "pdf";
  if (bytes.length >= 8 && bytes[0] === 0x89 && bytes[1] === 0x50 && bytes[2] === 0x4e && bytes[3] === 0x47) return "image";
  if (bytes.length >= 3 && bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) return "image";
  if (bytes.length >= 6 && bytes[0] === 0x47 && bytes[1] === 0x49 && bytes[2] === 0x46) return "image";
  if (bytes.length >= 12 && bytes[0] === 0x52 && bytes[1] === 0x49 && bytes[2] === 0x46 && bytes[3] === 0x46 && bytes[8] === 0x57) return "image";
  if (type.startsWith("image/") || /\.(png|jpe?g|gif|webp|svg)$/.test(lower)) return "image";
  if (type.startsWith("audio/") || /\.(m4a|mp3|wav|ogg|aac)$/.test(lower)) return "audio";
  if (type.startsWith("video/") || /\.(mp4|webm|mov)$/.test(lower)) return "video";
  if (type.includes("pdf") || lower.endsWith(".pdf")) return "pdf";
  if (type.includes("json") || lower.endsWith(".json")) return "json";
  if (type.includes("csv") || lower.endsWith(".csv")) return "csv";
  if (type.includes("markdown") || lower.endsWith(".md")) return "markdown";
  if (type.startsWith("text/") || lower.endsWith(".txt")) return "text";
  const sample = new TextDecoder("utf-8", { fatal: false }).decode(bytes.slice(0, 200)).trim();
  if (sample.startsWith("{") || sample.startsWith("[")) return "json";
  if (sample.includes(",") && sample.includes("\n")) return "csv";
  if (sample.startsWith("#") || sample.startsWith("- ")) return "markdown";
  if (sample && !sample.includes("\u0000")) return "text";
  return "binary";
}
