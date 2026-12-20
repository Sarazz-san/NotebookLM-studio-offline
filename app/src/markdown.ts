import { marked } from "marked";

const allowed = new Set(["A", "P", "BR", "STRONG", "EM", "CODE", "PRE", "UL", "OL", "LI", "H1", "H2", "H3", "H4", "BLOCKQUOTE", "HR", "TABLE", "THEAD", "TBODY", "TR", "TH", "TD"]);

export function renderMarkdown(source: string): string {
  const html = marked.parse(source, { async: false }) as string;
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
      if (!keepLink) node.removeAttribute(attribute.name);
    }
    if (node.tagName === "A") {
      node.setAttribute("rel", "noreferrer");
      node.setAttribute("target", "_blank");
    }
    sanitize(node);
  }
}
