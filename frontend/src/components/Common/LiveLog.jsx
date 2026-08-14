import { useEffect, useRef, useState } from "react";
import { api, describeError } from "../../api/client";

/**
 * Live pipeline log. While the run is in flight it consumes the SSE stream at
 * /api/runs/{id}/logs; once the run finishes it falls back to the persisted
 * log file. Shared by the Generate page and the Run detail page.
 */
export default function LiveLog({ runId, running, maxHeight = "max-h-96" }) {
  const [lines, setLines] = useState([]);
  const [loading, setLoading] = useState(false);
  const [streamError, setStreamError] = useState(null);
  const [fileError, setFileError] = useState(null);
  const [copied, setCopied] = useState(false);
  const bottomRef = useRef(null);
  const autoScroll = useRef(true);

  // ── While running: stream via SSE ──────────────────────────────────
  useEffect(() => {
    if (!runId || !running) return undefined;
    setLines([]);
    setStreamError(null);
    autoScroll.current = true;

    let evtSrc;
    try {
      evtSrc = new EventSource(`/api/runs/${encodeURIComponent(runId)}/logs`);
    } catch (e) {
      console.error("[ERPForge] could not open log stream", e);
      setStreamError("Live log stream unavailable — the run is still executing on the server.");
      return undefined;
    }

    evtSrc.onmessage = (e) => {
      if (e.data && e.data.trim()) {
        setLines((prev) => [...prev.slice(-500), e.data]);
      }
    };
    evtSrc.onerror = () => {
      // The stream closes normally when the pipeline ends; only surface this as
      // a notice, never as an error object.
      setStreamError("Log stream disconnected. Progress is still tracked above; reopen the run to see the saved log.");
      evtSrc.close();
    };
    return () => evtSrc.close();
  }, [runId, running]);

  // ── When the run completes (or on revisit): load the saved log file ────────
  useEffect(() => {
    if (!runId || running) return;
    setLoading(true);
    setFileError(null);
    api.getRunLogFile(runId)
      .then((data) => {
        if (Array.isArray(data?.lines) && data.lines.length > 0) setLines(data.lines);
      })
      .catch((e) => setFileError(describeError(e, "Could not load the saved log for this run.")))
      .finally(() => setLoading(false));
  }, [runId, running]);

  // ── Auto-scroll to bottom ──────────────────────────────────────────
  useEffect(() => {
    if (autoScroll.current) bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [lines]);

  function lineClass(line) {
    if (line.includes("ERROR") || line.includes("FAILED") || line.includes("❌")) return "text-red-400";
    if (line.includes("WARNING") || line.includes("warn")) return "text-amber-400";
    if (/\bStep \d+\/\d+/.test(line)) return "text-green-300 font-semibold";
    if (line.includes("RAG:") || line.includes("GEN:")) return "text-blue-300";
    return "text-gray-300";
  }

  function copyLog() {
    const text = lines.join("\n");
    if (!navigator.clipboard) return;
    navigator.clipboard.writeText(text)
      .then(() => {
        setCopied(true);
        setTimeout(() => setCopied(false), 1500);
      })
      .catch((e) => console.error("[ERPForge] clipboard write failed", e));
  }

  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between">
        <span className="text-xs text-gray-500">
          {running ? "Streaming live…" : `${lines.length} log line${lines.length === 1 ? "" : "s"}`}
        </span>
        <div className="flex items-center gap-3">
          <button
            onClick={copyLog}
            disabled={lines.length === 0}
            className="text-xs text-gray-400 hover:text-gray-700 disabled:opacity-30 disabled:cursor-not-allowed"
          >
            {copied ? "✓ Copied" : "⧉ Copy"}
          </button>
          <button
            onClick={() => {
              autoScroll.current = true;
              bottomRef.current?.scrollIntoView({ behavior: "smooth" });
            }}
            className="text-xs text-gray-400 hover:text-gray-700"
          >
            ↓ Scroll to bottom
          </button>
        </div>
      </div>

      <div
        className={`bg-gray-900 rounded-lg px-4 py-3 text-xs font-mono overflow-y-auto ${maxHeight}`}
        onScroll={(e) => {
          const el = e.currentTarget;
          autoScroll.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
        }}
      >
        {loading && <div className="text-gray-500">Loading log…</div>}
        {!loading && lines.length === 0 && (
          <div className="text-gray-500">
            {running ? "Waiting for the pipeline to emit its first line…" : "No log available for this run."}
          </div>
        )}
        {lines.map((line, i) => (
          <div key={i} className={lineClass(line)}>{line}</div>
        ))}
        <div ref={bottomRef} />
      </div>

      {streamError && running && (
        <div className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded px-3 py-1.5">
          {streamError}
        </div>
      )}
      {fileError && !running && (
        <div className="text-xs text-gray-500 bg-gray-50 border border-gray-200 rounded px-3 py-1.5">
          {fileError}
        </div>
      )}
    </div>
  );
}
