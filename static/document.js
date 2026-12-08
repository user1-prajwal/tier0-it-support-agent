import { api, bootAuth, el, positiveInt } from "./common.js";

const NOT_AVAILABLE =
  "This document is not available to you. It may not exist, may have been retired, " +
  "or your access may have changed.";

async function show() {
  const params = new URLSearchParams(window.location.search);
  const id = positiveInt(params.get("id"));
  const cited = positiveInt(params.get("chunk"));
  const error = document.getElementById("doc-error");
  if (!id) {
    error.textContent = "No document was named in this link.";
    return;
  }
  let doc;
  try {
    doc = await api(`/documents/${id}`);
  } catch (e) {
    if (e.status !== 401) error.textContent = e.status === 404 ? NOT_AVAILABLE : e.message;
    return;
  }
  error.textContent = "";
  document.title = `Tier0 - ${doc.title}`;
  document.getElementById("doc-title").textContent = doc.title;
  document.getElementById("doc-meta").textContent =
    `Access level: ${doc.classification}` + (doc.synthetic ? " · synthetic demo document" : "");
  const sections = document.getElementById("sections");
  sections.replaceChildren();
  let target = null;
  for (const s of doc.sections) {
    const node = el(
      "section",
      { class: s.chunk_id === cited ? "section cited" : "section", id: `chunk-${Number(s.chunk_id)}` },
      el("h2", { text: s.heading_path }),
      el("p", { text: s.text, class: "message" }),
    );
    if (s.chunk_id === cited) target = node;
    sections.append(node);
  }
  if (target) target.scrollIntoView({ block: "center" });
}

bootAuth({ onReady: show });