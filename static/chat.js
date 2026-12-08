import { api, ApiError, bootAuth, el, newKey, positiveInt } from "./common.js";

// What the status of a reply is called on screen. A status that is not listed is shown as "Reply".
const LABELS = {
  answered: "Answer from your documents",
  abstained: "Not found",
  degraded: "Sources only (no generated answer)",
  done: "Done (simulated)",
  pending_approval: "Waiting for approval",
  denied: "Not allowed",
  rephrase: "Please rephrase",
  unavailable: "Unavailable",
  failed: "Failed",
  rejected: "Rejected",
  expired: "Expired",
  uncertain: "Outcome unknown",
};
const POLL_MS = 5000;
const POLL_MAX = 120; // about ten minutes, then the person is told to look later
const TICKET_TEXT_MAX = 4000;
const SUMMARY_MAX = 200;

const log = document.getElementById("log");
const form = document.getElementById("ask-form");
const box = document.getElementById("question");
const send = document.getElementById("send");

function bubble(kind, ...children) {
  return el("div", { class: `bubble ${kind}` }, ...children);
}

function scrollDown() {
  if (log.lastElementChild) log.lastElementChild.scrollIntoView({ block: "end" });
}

// The link a citation points to: our own permission-checked document page.
function sourceHref(citation) {
  const document_id = positiveInt(citation.document_id);
  if (!document_id) return null;
  const chunk_id = positiveInt(citation.chunk_id);
  return `document.html?id=${document_id}` + (chunk_id ? `&chunk=${chunk_id}` : "");
}

// The answer as plain text, with [n] turned into a link to source n when there is such a source.
function messageNode(text, citations) {
  const paragraph = el("p", { class: "message" });
  const byNumber = new Map(citations.map((c) => [Number(c.number), c]));
  let last = 0;
  for (const match of text.matchAll(/\[(\d{1,3})\]/g)) {
    const citation = byNumber.get(Number(match[1]));
    const href = citation && sourceHref(citation);
    if (!href) continue;
    paragraph.append(text.slice(last, match.index), el("a", { class: "cite", href, text: match[0] }));
    last = match.index + match[0].length;
  }
  paragraph.append(text.slice(last));
  return paragraph;
}

function sourcesList(citations) {
  const list = el("ul", { class: "sources" });
  for (const c of citations) {
    const label = `[${Number(c.number)}] ${String(c.title)} › ${String(c.heading_path)}`;
    const href = sourceHref(c);
    list.append(el("li", {}, href ? el("a", { href, text: label }) : label));
  }
  return list;
}

// After a "not found" the person may ask for a ticket. Nothing is created until Confirm is
// clicked. The text is their own question, editable, and a double click sends one request: the
// Idempotency-Key stays the same until the text changes.
function ticketOffer(question, runId) {
  const holder = el("div", { class: "ticket" });
  const open = el("button", { type: "button", class: "secondary", text: "Create a ticket for the helpdesk" });
  open.addEventListener("click", () => {
    let key = newKey();
    const text = el("textarea", { rows: "4", maxlength: String(TICKET_TEXT_MAX), "aria-label": "Ticket text" });
    text.value = question;
    text.addEventListener("input", () => {
      key = newKey(); // a different request needs a different key
    });
    const message = el("p", { class: "hint", role: "status" });
    const confirm = el("button", { type: "button", text: "Confirm" });
    const cancel = el("button", { type: "button", class: "secondary", text: "Cancel" });
    cancel.addEventListener("click", () => holder.replaceChildren(open));
    confirm.addEventListener("click", async () => {
      const description = text.value.trim();
      if (!description) {
        message.textContent = "Please write something for the ticket.";
        return;
      }
      confirm.disabled = true;
      message.textContent = "Creating the ticket…";
      try {
        const ticket = await api("/tickets", {
          method: "POST",
          headers: { "Idempotency-Key": key },
          body: {
            summary: description.split("\n")[0].trim().slice(0, SUMMARY_MAX),
            description,
            category: "other",
            source_run_id: runId,
          },
        });
        holder.replaceChildren(el("p", { text: `Ticket #${Number(ticket.ticket_id)} created.` }));
      } catch (error) {
        message.textContent = error.message;
        confirm.disabled = false;
      }
    });
    holder.replaceChildren(
      el("p", { class: "hint", text: "This text will be saved in a helpdesk ticket and can be read by helpdesk staff." }),
      text,
      el("div", { class: "row" }, confirm, cancel),
      message,
    );
  });
  holder.append(open);
  return holder;
}

function renderReply(reply, runId, question) {
  const status = Object.hasOwn(LABELS, reply.status) ? reply.status : "other";
  const citations = Array.isArray(reply.citations) ? reply.citations : [];
  const wrap = el("div", { class: `bubble reply s-${status}` });
  wrap.append(
    el("span", { class: "chip", text: LABELS[status] ?? "Reply" }),
    messageNode(String(reply.message ?? ""), citations),
  );
  if (citations.length) wrap.append(sourcesList(citations));
  if (status === "done") {
    wrap.append(el("p", { class: "hint", text: "This ran against the simulated directory. Nothing real changed." }));
  }
  if (status === "pending_approval") {
    wrap.append(el("p", { class: "hint", text: "Waiting for a person to decide. This page checks every 5 seconds." }));
  }
  if (reply.ticket_offer === true) wrap.append(ticketOffer(question, runId));
  return wrap;
}

// A request that is waiting for a person: look at the run now and then until it has an answer.
function watch(runId, holder, question, tries = 0) {
  setTimeout(async () => {
    try {
      const run = await api(`/runs/${runId}`);
      if (run.status !== "AWAITING_APPROVAL" && run.status !== "RUNNING" && run.reply) {
        holder.replaceChildren(renderReply(run.reply, runId, question));
        return;
      }
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) return; // the login form is showing
    }
    if (tries + 1 < POLL_MAX) {
      watch(runId, holder, question, tries + 1);
    } else {
      holder.append(el("p", { class: "hint", text: "Still waiting. You can check this request later on the Runs page." }));
    }
  }, POLL_MS);
}

let busy = false;
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = box.value.trim();
  if (!question || busy) return;
  busy = true;
  send.disabled = true;
  log.append(bubble("user", el("p", { text: question })));
  box.value = "";
  const working = bubble("reply working", el("p", { class: "hint", text: "Working…" }));
  log.append(working);
  scrollDown();
  try {
    const run = await api("/chat", {
      method: "POST",
      body: { question },
      headers: { "Idempotency-Key": newKey() }, // a new key for every submit
    });
    const reply = run.reply ?? { status: "failed", message: "No reply was stored for this request." };
    const holder = el("div");
    holder.append(renderReply(reply, run.run_id, question));
    working.replaceWith(holder);
    if (run.status === "AWAITING_APPROVAL" || run.status === "RUNNING") {
      watch(run.run_id, holder, question);
    }
  } catch (error) {
    const text = error instanceof ApiError ? error.message : "Something went wrong in this page.";
    working.replaceWith(bubble("reply error", el("p", { class: "error", text })));
  } finally {
    busy = false;
    send.disabled = false;
    box.focus();
    scrollDown();
  }
});

box.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") form.requestSubmit();
});

bootAuth();