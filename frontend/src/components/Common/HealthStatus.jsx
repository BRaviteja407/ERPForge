import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { api, describeError } from "../../api/client";
import { StatusDot } from "./States";

/**
 * Polls /api/healthz. Returns the raw payload plus a "checking" flag and a
 * readable error string — never a raw error object.
 */
export function useHealth(intervalMs = 30000) {
  const [health, setHealth] = useState(null);
  const [checking, setChecking] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    let cancelled = false;
    const check = () => {
      api.health()
        .then((h) => {
          if (cancelled) return;
          setHealth(h);
          setError(null);
          setChecking(false);
        })
        .catch((e) => {
          if (cancelled) return;
          setHealth(null);
          setError(describeError(e, "Could not reach the ERPForge backend."));
          setChecking(false);
        });
    };
    check();
    const id = setInterval(check, intervalMs);
    return () => { cancelled = true; clearInterval(id); };
  }, [intervalMs]);

  return { health, checking, error };
}

/** "ok" | "bad" | "unknown" for the database connection. */
export function dbState(health, checking) {
  if (checking && !health) return "unknown";
  if (!health) return "bad";
  return health.db_connected ? "ok" : "bad";
}

/**
 * "ok" | "bad" | "unknown" for the LLM. `llm_connected` is a newer field —
 * when the backend does not report it we stay neutral rather than alarming.
 */
export function llmState(health, checking) {
  if (checking && !health) return "unknown";
  if (!health) return "bad";
  if (typeof health.llm_connected !== "boolean") return "unknown";
  return health.llm_connected ? "ok" : "bad";
}

export function llmModelName(health) {
  return health?.llm_model || "model not reported";
}

export function llmDetailText(health, state) {
  const detail = typeof health?.llm_detail === "string" ? health.llm_detail.trim() : "";
  if (detail) return detail;
  if (state === "ok") return `Model ${llmModelName(health)} is available.`;
  if (state === "bad") {
    return "Ollama did not respond. Start it with `ollama serve`, then pull the configured model.";
  }
  return "This backend build does not report Ollama status.";
}

const TEXT_CLASS = {
  ok: "text-green-700",
  bad: "text-red-600",
  unknown: "text-gray-400",
};

/** Compact inline pill — used in the top bar. */
export function StatusPill({ state, label, title }) {
  return (
    <span
      className={`flex items-center gap-1.5 text-xs font-medium cursor-default ${TEXT_CLASS[state] || TEXT_CLASS.unknown}`}
      title={title || ""}
    >
      <StatusDot state={state} />
      {label}
    </span>
  );
}

export function CheckingPill({ label }) {
  return (
    <span className="flex items-center gap-1.5 text-gray-400 text-xs">
      <Loader2 className="w-3.5 h-3.5 animate-spin" />
      {label}
    </span>
  );
}

const CARD_CLASS = {
  ok: "bg-green-50 border-green-200 text-green-800",
  bad: "bg-red-50 border-red-200 text-red-800",
  unknown: "bg-gray-50 border-gray-200 text-gray-600",
};

/**
 * Larger status card with a headline and an actionable detail line. Used on the
 * Generate page for both the D365 and the Ollama connection.
 */
export function StatusCard({ state, title, detail, checking = false, checkingLabel = "Checking…" }) {
  if (checking) {
    return (
      <div className="flex items-center gap-2 border border-gray-200 bg-gray-50 rounded-md px-3 py-2.5 text-sm text-gray-500">
        <Loader2 className="w-4 h-4 animate-spin shrink-0" />
        {checkingLabel}
      </div>
    );
  }
  return (
    <div className={`flex items-start gap-2 border rounded-md px-3 py-2.5 text-sm ${CARD_CLASS[state] || CARD_CLASS.unknown}`}>
      <span className="mt-1 shrink-0"><StatusDot state={state} /></span>
      <div className="min-w-0">
        <div className="font-medium">{title}</div>
        {detail && <div className="text-xs mt-0.5 opacity-90 break-words">{detail}</div>}
      </div>
    </div>
  );
}
