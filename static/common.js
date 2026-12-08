// Shared helpers for every page. No framework, no build step.
//
// Rule for the whole UI (BRIEF section 11): text that came from the server, a model or a document
// is only ever put on the page with textContent or a text node, never as HTML. el() below is the
// one way pages build elements, and it has no way to pass HTML in.

const TOKEN_KEY = "tier0.token";

export function getToken() {
  try {
    return sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null; // storage can be blocked: the page still works, you just sign in again
  }
}

export function setToken(token) {
  try {
    if (token) sessionStorage.setItem(TOKEN_KEY, token);
    else sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    /* nothing to do */
  }
}

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

function describe(data, status) {
  const detail = data && data.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail.map((d) => (d && typeof d.msg === "string" ? d.msg : "")).filter(Boolean);
    if (messages.length) return messages.join(" ");
  }
  if (detail && typeof detail.message === "string") return detail.message;
  if (status === 429) return "Too many requests. Try again shortly.";
  if (status >= 500) return "The server had a problem. Please try again.";
  return "The request was not accepted.";
}

// A new Idempotency-Key. crypto.randomUUID needs a secure context, so keep a fallback.
export function newKey() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

export async function api(path, { method = "GET", body, headers = {}, auth = true } = {}) {
  const sent = { ...headers };
  if (body !== undefined) sent["Content-Type"] = "application/json";
  const token = auth ? getToken() : null;
  if (token) sent.Authorization = `Bearer ${token}`;

  let response;
  try {
    response = await fetch(path, {
      method,
      headers: sent,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Check your connection and try again.");
  }
  let data = null;
  try {
    data = await response.json();
  } catch {
    /* an empty or non-JSON body */
  }
  if (!response.ok) {
    if (response.status === 401 && auth) {
      setToken(null);
      window.dispatchEvent(new Event("tier0:session-ended"));
    }
    throw new ApiError(response.status, describe(data, response.status));
  }
  return data;
}

// Only http, https and relative links may become a link on the page (relative ones resolve to
// the page's own http or https address). javascript: and data: links are refused.
export function isSafeLink(value) {
  try {
    const url = new URL(String(value), window.location.href);
    return url.protocol === "http:" || url.protocol === "https:";
  } catch {
    return false;
  }
}

// Build an element. `text` becomes textContent. Children may be nodes or plain strings (which
// become text nodes). There is deliberately no way to pass HTML, and no inline event handlers.
export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) throw new Error("use addEventListener, not inline handlers");
    else if (key === "href" && !isSafeLink(value)) continue; // an unsafe link is simply not a link
    else node.setAttribute(key, value);
  }
  for (const child of children) if (child) node.append(child);
  return node;
}

export function positiveInt(value) {
  const n = Number(value);
  return Number.isInteger(n) && n > 0 ? n : null;
}

const byId = (id) => document.getElementById(id);

// Show the login form until there is a valid session. The pages' own listeners are attached once
// when the page loads, so signing in again after a session ends never doubles them.
export async function bootAuth({ onReady } = {}) {
  const login = byId("login");
  const app = byId("app");

  function showLogin(message) {
    app.hidden = true;
    login.hidden = false;
    byId("login-error").textContent = message || "";
  }

  async function enter() {
    if (!getToken()) return showLogin("");
    let me;
    try {
      me = await api("/auth/me");
    } catch (error) {
      if (error.status === 401) return showLogin("Your session has ended. Please sign in again.");
      return showLogin(error.message);
    }
    login.hidden = true;
    app.hidden = false;
    byId("who").textContent = `${me.display_name} (${me.role})`;
    if (onReady) await onReady(me);
  }

  byId("login-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = byId("login-button");
    button.disabled = true;
    try {
      const data = await api("/auth/login", {
        method: "POST",
        auth: false,
        body: { email: byId("email").value.trim(), password: byId("password").value },
      });
      byId("password").value = "";
      setToken(data.access_token);
      await enter();
    } catch (error) {
      showLogin(error.message);
    } finally {
      button.disabled = false;
    }
  });

  byId("signout").addEventListener("click", () => {
    setToken(null);
    window.location.reload();
  });
  window.addEventListener("tier0:session-ended", () =>
    showLogin("Your session has ended. Please sign in again."),
  );

  await enter();
}