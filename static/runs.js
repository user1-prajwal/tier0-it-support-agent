import { api, ApiError, bootAuth, el, positiveInt } from "./common.js";

// This page only reads. It never sends anything but GET requests.
const QUESTION_PREVIEW = 200;

const list = document.getElementById("runs");
const listStatus = document.getElementById("list-status");
const refresh = document.getElementById("refresh");

function when(value) {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
}

function preview(text) {
  const value = String(text);
  return value.length > QUESTION_PREVIEW ? `${value.slice(0, QUESTION_PREVIEW)}…` : value;
}

// A class name is only built from a plain lowercase word, never from text the server sent.
function statusClass(value) {
  return /^[a-z_]{1,30}$/.test(String(value)) ? `s-${value}` : "s-other";
}

function cell(value) {
  return el("td", { text: value === null || value === undefined ? "" : String(value) });
}

function stepsTable(steps) {
  if (!steps.length) return el("p", { class: "hint", text: "No steps were recorded." });
  const head = ["#", "Step", "Input", "Output", "ms", "Tokens in/out", "Provider", "Trust", "Cached", "Error"];
  const table = el(
    "table",
    { class: "steps" },
    el("thead", {}, el("tr", {}, ...head.map((name) => el("th", { text: name })))),
  );
  const body = el("tbody");
  for (const s of steps) {
    const tokens = s.tokens_in === null && s.tokens_out === null ? "" : `${s.tokens_in ?? "-"} / ${s.tokens_out ?? "-"}`;
    const provider = [s.provider, s.model].filter(Boolean).join(" / ");
    body.append(
      el(
        "tr",
        {},
        cell(s.seq),
        cell(s.step_type),
        cell(s.input_summary),
        cell(s.output_summary),
        cell(s.latency_ms === null || s.latency_ms === undefined ? "" : Math.round(s.latency_ms)),
        cell(tokens),
        cell(provider),
        cell(s.trust_class),
        cell(s.cached ? "yes" : "no"),
        cell(s.error),
      ),
    );
  }
  table.append(body);
  return el("div", { class: "table-wrap" }, table);
}

// Citations link to our own permission-checked document page.
function sourceHref(citation) {
  const documentId = positiveInt(citation.document_id);
  if (!documentId) return null;
  const chunkId = positiveInt(citation.chunk_id);
  return `document.html?id=${documentId}` + (chunkId ? `&chunk=${chunkId}` : "");
}

function detailView(run) {
  const parts = [];
  parts.push(el("p", { class: "message", text: run.question }));
  if (run.reply) {
    const box = el("div", { class: `bubble reply ${statusClass(run.reply.status)}` });
    box.append(el("span", { class: "chip", text: String(run.reply.status) }), el("p", { class: "message", text: String(run.reply.message ?? "") }));
    const citations = Array.isArray(run.reply.citations) ? run.reply.citations : [];
    if (citations.length) {
      const sources = el("ul", { class: "sources" });
      for (const c of citations) {
        const label = `[${Number(c.number)}] ${String(c.title)} › ${String(c.heading_path)}`;
        const href = sourceHref(c);
        sources.append(el("li", {}, href ? el("a", { href, text: label }) : label));
      }
      box.append(sources);
    }
    parts.push(box);
  } else {
    parts.push(el("p", { class: "hint", text: "No answer has been stored yet. The request may still be running." }));
  }
  const facts = [
    ["Request id", run.request_id],
    ["Provider", [run.provider, run.model].filter(Boolean).join(" / ")],
    ["Total tokens", run.total_tokens],
    ["Finished", when(run.finished_at)],
  ].filter(([, value]) => value !== null && value !== undefined && value !== "");
  if (facts.length) {
    const dl = el("dl", { class: "args" });
    for (const [name, value] of facts) dl.append(el("dt", { text: name }), el("dd", { text: String(value) }));
    parts.push(dl);
  }
  parts.push(el("h3", { text: "Steps" }), stepsTable(Array.isArray(run.steps) ? run.steps : []));
  return parts;
}

function runCard(item) {
  const id = positiveInt(item.id);
  if (!id) return null;
  const details = el("div", { class: "run-details", hidden: "" });
  const open = el("button", { type: "button", class: "secondary", text: "Details" });
  let loaded = false;
  open.addEventListener("click", async () => {
    if (loaded) {
      details.hidden = !details.hidden;
      open.textContent = details.hidden ? "Details" : "Hide";
      return;
    }
    open.disabled = true;
    details.hidden = false;
    details.replaceChildren(el("p", { class: "hint", text: "Loading…" }));
    try {
      const run = await api(`/runs/${id}`);
      details.replaceChildren(...detailView(run));
      loaded = true;
      open.textContent = "Hide";
    } catch (error) {
      details.replaceChildren(el("p", { class: "error", text: error instanceof ApiError ? error.message : "Something went wrong." }));
    } finally {
      open.disabled = false;
    }
  });
  const outcome = item.outcome ? ` · ${item.outcome}` : "";
  return el(
    "section",
    { class: "card run" },
    el("p", { class: "hint", text: `#${id} · ${item.status}${outcome} · ${when(item.started_at)}` }),
    el("p", { class: "message", text: preview(item.question) }),
    el("div", { class: "row" }, open),
    details,
  );
}

async function load() {
  listStatus.textContent = "Loading…";
  refresh.disabled = true;
  try {
    const items = await api("/runs");
    const cards = items.map(runCard).filter(Boolean);
    list.replaceChildren(...cards);
    listStatus.textContent = cards.length ? `${cards.length} shown.` : "You have no runs yet. Ask something on the Chat page.";
  } catch (error) {
    list.replaceChildren();
    listStatus.textContent = error instanceof ApiError ? error.message : "Something went wrong.";
  } finally {
    refresh.disabled = false;
  }
}

refresh.addEventListener("click", load);
bootAuth({ onReady: load });