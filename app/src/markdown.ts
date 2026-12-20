import { marked } from "marked";

const allowed = new Set([
  "A", "P", "BR", "STRONG", "EM", "CODE", "PRE", "UL", "OL", "LI",
  "H1", "H2", "H3", "H4", "H5", "H6", "BLOCKQUOTE", "HR",
  "TABLE", "THEAD", "TBODY", "TR", "TH", "TD", "IMG", "DEL", "SUP", "SUB",
]);

export function renderMarkdown(source: string): string {
  const html = marked.parse(source, { async: false, gfm: true }) as string;
  const template = document.createElement("template");
  template.innerHTML = html;
  sanitize(template.content);
  return template.innerHTML;
}

function sanitize(root: ParentNode): void {
  for (const node of [...root.childNodes]) {
    if (node.nodeType === Node.TEXT_NODE) continue;
    if (!(node instanceof HTMLElement) || !allowed.has(node.tagName)) {
      node.remove();
      continue;
    }
    for (const attribute of [...node.attributes]) {
      const keepLink = node.tagName === "A" && attribute.name === "href" && /^(https?:|mailto:|#)/i.test(attribute.value);
      const keepImage = node.tagName === "IMG" && (
        (attribute.name === "src" && /^(https?:|\/library\/|data:image\/)/i.test(attribute.value))
        || attribute.name === "alt"
      );
      if (!keepLink && !keepImage) node.removeAttribute(attribute.name);
    }
    if (node.tagName === "A") {
      node.setAttribute("rel", "noreferrer");
      node.setAttribute("target", "_blank");
    }
    if (node.tagName === "IMG" && !node.getAttribute("src")) node.remove();
    sanitize(node);
  }
}
