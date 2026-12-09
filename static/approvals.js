import { api, ApiError, bootAuth, el, positiveInt } from "./common.js";

const NOTE_MAX = 500; // the same limit the server enforces
// After these the request is simply not decidable any more, so the buttons stay off.
const FINAL_ERRORS = new Set([403, 404, 409]);

const pending = document.getElementById("pending");
const listStatus = document.getElementById("list-status");
const refresh = document.getElementById("refresh");
let inFlight = 0; // decisions being sent; Refresh waits so it cannot replace a card under them

function when(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
}

function show(value) {
  return typeof value === "string" ? value : JSON.stringify(value);
}

// Exactly what will run, so the person can read it before approving. Text only.
function argumentsList(args) {
  const list = el("dl", { class: "args" });
  const entries = args && typeof args === "object" ? Object.entries(args) : [];
  if (!entries.length) list.append(el("dt", { text: "(no arguments)" }));
  for (const [name, value] of entries) {
    list.append(el("dt", { text: name }), el("dd", { text: show(value) }));
  }
  return list;
}

function approvalCard(item) {
  const id = positiveInt(item.id);
  if (!id) return null;
  const note = el("input", { id: `note-${id}`, type: "text", maxlength: String(NOTE_MAX) });
  const approve = el("button", { type: "button", text: "Approve" });
  const reject = el("button", { type: "button", class: "secondary", text: "Reject" });
  const message = el("p", { class: "hint", role: "status" });
  const card = el(
    "section",
    { class: "card approval" },
    el("h3", { text: String(item.tool) }),
    el("p", {
      text: `Requested by ${item.requested_by}. Needs the ${item.required_role} role.`,
    }),
    argumentsList(item.args),
    el("p", {
      class: "hint",
      text: `Requested ${when(item.requested_at)}. Expires ${when(item.expires_at)}.`,
    }),
    el("label", { for: `note-${id}`, text: "Note (optional)" }),
    note,
    el("div", { class: "row" }, approve, reject),
    message,
  );

  async function decide(decision) {
    approve.disabled = reject.disabled = true; // one click, one request
    message.textContent = "Sending your decision…";
    inFlight += 1;
    refresh.disabled = true;
    try {
      const done = await api(`/approvals/${id}/decision`, {
        method: "POST",
        // Only the decision and a note. Who is deciding comes from the sign-in, never from here.
        body: { decision, note: note.value.trim() || null },
      });
      const lines = [
        el("p", { text: `Request #${id}: ${done.approval_status}. Action: ${done.invocation_status}.` }),
      ];
      if (done.result) lines.push(el("p", { class: "hint", text: show(done.result) }));
      card.replaceChildren(...lines);
      card.classList.add("decided");
    } catch (error) {
      message.textContent = error instanceof ApiError ? error.message : "Something went wrong.";
      const stale = error instanceof ApiError && FINAL_ERRORS.has(error.status);
      if (stale) message.append(" Refresh the list to see what is waiting now.");
      else approve.disabled = reject.disabled = false; // a network or server problem: try again
    } finally {
      inFlight -= 1;
      refresh.disabled = inFlight > 0;
    }
  }
  approve.addEventListener("click", () => decide("approve"));
  reject.addEventListener("click", () => decide("reject"));
  return card;
}

async function load() {
  listStatus.textContent = "Loading…";
  refresh.disabled = true;
  try {
    const items = await api("/approvals");
    const cards = items.map(approvalCard).filter(Boolean);
    pending.replaceChildren(...cards);
    listStatus.textContent = cards.length ? `${cards.length} waiting.` : "Nothing is waiting for you.";
  } catch (error) {
    pending.replaceChildren();
    listStatus.textContent = error instanceof ApiError ? error.message : "Something went wrong.";
  } finally {
    refresh.disabled = inFlight > 0;
  }
}

refresh.addEventListener("click", load);
bootAuth({ onReady: load });