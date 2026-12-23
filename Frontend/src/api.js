// ---- Backend address ------------------------------------------------------------------------
// Empty (the default) means the same address as the page: the Vite dev/preview server passes
// /api on to the backend. When the backend is deployed separately (for example on Render), set
// VITE_API_URL to its address, such as https://tickets-backend.onrender.com, before building.
const API_BASE = (import.meta.env.VITE_API_URL || "").trim().replace(/\/+$/, "");

// ---- Sign-in token (only used when the backend has APP_PASSWORD set) -----------------------
// Kept in sessionStorage: it lasts until the browser tab is closed.
const TOKEN_KEY = "ticket-app-token";

function getToken() {
  try {
    return window.sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

function setToken(token) {
  try {
    if (token) window.sessionStorage.setItem(TOKEN_KEY, token);
    else window.sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage blocked: the user will need to sign in again after a reload */
  }
}

// Thrown when the backend says "Please sign in" (no token, wrong token, or expired).
export class AuthRequiredError extends Error {}

async function send(url, options = {}) {
  const token = getToken();
  const headers = { ...(options.headers || {}), ...(token ? { Authorization: `Bearer ${token}` } : {}) };
  let response;
  try {
    response = await fetch(API_BASE + url, { ...options, headers });
  } catch {
    throw new Error(
      API_BASE
        ? `Cannot reach the backend at ${API_BASE}. It may be starting up, or CORS_ORIGINS on the backend may not include this page's address.`
        : "Cannot reach the backend. Is it running on port 8000?",
    );
  }
  if (response.status === 401 && url !== "/api/login") {
    setToken(null);
    throw new AuthRequiredError("Please sign in.");
  }
  return response;
}

async function request(url, options) {
  const response = await send(url, options);
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(body?.detail || `The server returned an error (${response.status}).`);
  }
  return body;
}

export async function login(password) {
  const body = await request("/api/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password }),
  });
  setToken(body.token || null);
}

// Sends an Excel file to the backend and returns the parsed tickets.
export function readExcel(file, sheet) {
  const form = new FormData();
  form.append("file", file);
  if (sheet) form.append("sheet", sheet);
  return request("/api/excel/read", { method: "POST", body: form });
}

// { mode: "claude" | "gemini" | "demo", model, reason }
export function getAIStatus() {
  return request("/api/ai/status");
}

// Builds the Excel export on the server and returns it as a Blob.
// items: [{ ticket, result | null }]
export async function exportExcel(fileName, sheet, items) {
  const response = await send("/api/excel/export", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ file_name: fileName, sheet, items }),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(body?.detail || `Export failed (${response.status}).`);
  }
  return response.blob();
}

// Downloads a reusable-component file (served by the Reusable Component Assistant, via our backend).
export async function downloadComponentFile(fileId) {
  const response = await send(`/api/components/files/${fileId}/download`);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(body?.detail || `Download failed (${response.status}).`);
  }
  return response.blob();
}

// Returns { ticket_id, row, source, model, analysis: {...}, components: [...], components_note }.
export function analyzeTicket(ticket) {
  return request("/api/ai/analyze", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ticket }),
  });
}
