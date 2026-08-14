import axios from "axios";

const client = axios.create({
  baseURL: "/api",
  timeout: 60000,
  headers: { "Content-Type": "application/json" },
});

// ── Error normalisation ───────────────────────────────────────────────────────
// Every page routes its failures through describeError(). The raw error object
// (and any server traceback) goes to the browser console for debugging; the UI
// only ever receives a short, readable sentence. Nothing here can return
// "undefined", "[object Object]" or a multi-line stack trace.

const NETWORK_HINT =
  "Cannot reach the ERPForge backend. Start the API (uvicorn backend.main:app --port 8000) and try again.";

/** First non-empty line of an arbitrary string, trimmed to a sane length. */
export function readableMessage(value, fallback = "") {
  const line = firstMeaningfulLine(value ?? "");
  return line || fallback;
}

function firstMeaningfulLine(value) {
  const line = String(value)
    .split("\n")
    .map((s) => s.trim())
    .filter(Boolean)[0] || "";
  return line.length > 300 ? `${line.slice(0, 300)}…` : line;
}

function isNetworkFailure(err) {
  if (!err) return false;
  if (err.code === "ERR_NETWORK") return true;
  if (err.message === "Network Error" || err.message === "Failed to fetch") return true;
  // axios populates .request but leaves .response undefined when nothing came back
  if (err.request && !err.response) return true;
  return false;
}

export function describeError(err, fallback = "Something went wrong. See the browser console for details.") {
  if (err) console.error("[ERPForge]", err);
  if (!err) return fallback;
  if (isNetworkFailure(err)) return NETWORK_HINT;
  if (err.code === "ECONNABORTED") {
    return "The request timed out waiting for the backend. A full database scan can take a while — try again.";
  }

  const detail = err?.response?.data?.detail;
  if (typeof detail === "string" && detail.trim()) return firstMeaningfulLine(detail);
  if (Array.isArray(detail) && detail.length) {
    const msg = detail[0]?.msg || detail[0]?.message;
    if (msg) return firstMeaningfulLine(msg);
  }
  if (detail && typeof detail === "object") {
    const msg = detail.msg || detail.message;
    if (msg) return firstMeaningfulLine(msg);
  }

  const status = err?.response?.status;
  if (status === 404) return "Not found on the server (404).";
  if (status === 503) return "The backend reports a dependency is unavailable (503). Check the database and LLM connections.";
  if (status >= 500) return "The backend hit an internal error. Check the API console for the full traceback.";

  if (typeof err.message === "string" && err.message.trim()) return firstMeaningfulLine(err.message);
  return fallback;
}

// Build a URL under /api/files/. Artefact paths come from a Windows backend so
// they can contain backslashes — normalise and encode each segment.
function fileUrl(path) {
  const normalised = String(path ?? "").replace(/\\/g, "/");
  return `/api/files/${normalised.split("/").filter(Boolean).map(encodeURIComponent).join("/")}`;
}

// Fetch a run artefact. Throws an error shaped so describeError() understands it.
export async function fetchArtefact(path, { as = "json" } = {}) {
  const res = await fetch(fileUrl(path));
  if (!res.ok) {
    const err = new Error(`Artefact request failed (${res.status})`);
    err.response = { status: res.status, data: {} };
    throw err;
  }
  return as === "json" ? res.json() : res.text();
}

export const api = {
  health: () => client.get("/healthz").then((r) => r.data),
  generate: (module, refreshSchema = false, requirement = "") =>
    client.post("/generate", { module, refresh_schema: refreshSchema, requirement }).then((r) => r.data),
  listRuns: (module) =>
    client.get("/runs", { params: module ? { module } : {} }).then((r) => r.data),
  getRun: (runId) => client.get(`/runs/${runId}`).then((r) => r.data),
  listRunFiles: (runId) => client.get(`/runs/${runId}/files`).then((r) => r.data),
  cancelRun: (runId) => client.post(`/runs/${runId}/cancel`).then((r) => r.data),
  fileUrl,
  getSchema: (module) => client.get(`/schema/${module}`).then((r) => r.data),
  getERD: (module) => client.get(`/erd/${module}`).then((r) => r.data),
  getRunLogFile: (runId) => client.get(`/runs/${runId}/logfile`).then((r) => r.data),
  // Canonical predefined requirement text + contractual object names, held
  // backend-side in prompts/templates.py so the naming contract cannot drift.
  getPrompts: () => client.get("/prompts").then((r) => r.data),
  getSettings: () => client.get("/settings").then((r) => r.data),
  saveSettings: (data) => client.post("/settings", data).then((r) => r.data),
  getFullERD: (refresh = false) =>
    client.get("/erd", { params: refresh ? { refresh: true } : {} }).then((r) => r.data),
};

export default client;
