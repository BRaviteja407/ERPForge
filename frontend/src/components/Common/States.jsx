import { AlertCircle, Inbox, Loader2, RefreshCw } from "lucide-react";

/**
 * Shared loading / empty / error blocks so every page in ERPForge presents the
 * same three states in the same way. Errors are always plain sentences —
 * describeError() in api/client.js does the console logging and normalisation.
 */

export function LoadingState({ label = "Loading…", hint = null, className = "" }) {
  return (
    <div className={`flex flex-col items-center justify-center gap-2 py-10 text-gray-500 ${className}`}>
      <div className="flex items-center gap-2 text-sm">
        <Loader2 className="w-4 h-4 animate-spin text-forge-400" />
        {label}
      </div>
      {hint && <div className="text-xs text-gray-400 text-center max-w-sm">{hint}</div>}
    </div>
  );
}

export function EmptyState({ title = "Nothing here yet", hint = null, action = null, className = "" }) {
  return (
    <div className={`flex flex-col items-center justify-center gap-2 py-10 text-center ${className}`}>
      <Inbox className="w-6 h-6 text-forge-200" />
      <div className="text-sm text-gray-500">{title}</div>
      {hint && <div className="text-xs text-gray-400 max-w-sm">{hint}</div>}
      {action}
    </div>
  );
}

/**
 * `message` must already be a readable sentence (use describeError).
 * `suggestion` is the "what do I do about it" line shown underneath.
 */
export function ErrorState({
  message,
  suggestion = null,
  onRetry = null,
  tone = "error",
  className = "",
}) {
  const palette =
    tone === "warning"
      ? "bg-amber-50 border-amber-200 text-amber-800"
      : "bg-red-50 border-red-200 text-red-800";
  return (
    <div className={`flex items-start gap-2 border rounded-md px-4 py-3 text-sm ${palette} ${className}`}>
      <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
      <div className="min-w-0">
        <div className="font-medium break-words">{message || "Something went wrong."}</div>
        {suggestion && <div className="mt-0.5 text-xs opacity-90 break-words">{suggestion}</div>}
        {onRetry && (
          <button
            onClick={onRetry}
            className="mt-2 inline-flex items-center gap-1.5 px-2.5 py-1 text-xs rounded border border-black/10 bg-white/70 hover:bg-white transition"
          >
            <RefreshCw className="w-3 h-3" /> Try again
          </button>
        )}
      </div>
    </div>
  );
}

/**
 * Green / red status dot with an optional pulse — the pattern used for the
 * D365 connection indicator in the top bar. Reused for the Ollama indicator so
 * both connection lights read identically.
 */
export function StatusDot({ state = "unknown" }) {
  if (state === "ok") {
    return (
      <span className="relative flex h-2.5 w-2.5">
        <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-green-400 opacity-75" />
        <span className="relative inline-flex rounded-full h-2.5 w-2.5 bg-green-500" />
      </span>
    );
  }
  if (state === "bad") {
    return <span className="h-2.5 w-2.5 rounded-full bg-red-500 inline-block" />;
  }
  return <span className="h-2.5 w-2.5 rounded-full bg-gray-300 inline-block" />;
}
