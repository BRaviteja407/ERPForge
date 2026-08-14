import React, { useEffect, useState } from "react";
import { useParams, Link, useNavigate } from "react-router-dom";
import { api, readableMessage } from "../api/client";

// Only use icons guaranteed to exist in lucide-react 0.456
import {
  Loader2, Download, FileText, AlertTriangle, CheckCircle2,
  XCircle, Clock, ChevronLeft,
} from "lucide-react";

const STEPS = [
  { key: "llm_preflight",      label: "LLM Preflight",      desc: "Step 0 — confirms the Ollama server is reachable and the configured model is pulled, before any database work begins" },
  { key: "db_connect",         label: "DB Connection",      desc: "Opens shared pyodbc connection to D365 SQL Server and verifies liveness with SELECT 1" },
  { key: "schema_ingest",      label: "Schema Ingest",      desc: "Agent 1 — reads INFORMATION_SCHEMA, applies fuzzy table name matching, builds raw schema dict for the module" },
  { key: "schema_graph",       label: "Graph + ERD",        desc: "Agent 2 — builds NetworkX directed graph from FK relationships, computes BFS join paths, derives ERD JSON" },
  { key: "enrichment",         label: "RAG Enrichment",     desc: "Agent 3 — one LLM call per table: enriches columns with business meaning and SLT/SAP field mappings using LangChain PydanticParser" },
  { key: "generation",         label: "LLM Generation",     desc: "Agent 4 — sends enriched schema + join paths + SLT targets to the configured LLM (Ollama by default), generates T-SQL replication view + loader procedure + field mapping registry" },
  { key: "validation",         label: "Validation",         desc: "Agent 5 — sqlfluff lint, SET NOEXEC ON parse against live DB, type-safety concatenation check, execution plan capture" },
  { key: "registry_alignment", label: "Registry Alignment", desc: "Agent 6 — CF_E_* column coverage check, registry-SQL cross-validation, GL coupling warning if AP/AR not also generated" },
];

// ── Validation badges ────────────────────────────────────────────────────────
// The four graded checks are shown as pass / partial / fail badges rather than
// raw JSON. The full report stays available in the collapsed section below.

const BADGE_STYLE = {
  pass:    { cls: "bg-green-100 text-green-800 border-green-200", text: "PASS" },
  fail:    { cls: "bg-red-100 text-red-800 border-red-200",       text: "FAIL" },
  partial: { cls: "bg-amber-100 text-amber-800 border-amber-200", text: "PARTIAL" },
  warn:    { cls: "bg-amber-100 text-amber-800 border-amber-200", text: "WARNING" },
  unknown: { cls: "bg-gray-100 text-gray-500 border-gray-200",    text: "N/A" },
};

// Older run records predate some of these fields — treat missing as unknown
// rather than rendering a misleading FAIL.
function badgeState(value) {
  if (value === true) return "pass";
  if (value === false) return "fail";
  return "unknown";
}

function CheckRow({ label, state = "unknown", detail }) {
  const badge = BADGE_STYLE[state] || BADGE_STYLE.unknown;
  const Icon =
    state === "pass" ? CheckCircle2 :
    state === "fail" ? XCircle :
    state === "unknown" ? Clock : AlertTriangle;
  return (
    <div className="flex items-start gap-2 bg-white border border-forge-200 rounded-lg px-3 py-2.5">
      <Icon className={`w-4 h-4 mt-0.5 shrink-0 ${
        state === "pass" ? "text-green-600" :
        state === "fail" ? "text-red-600" :
        state === "unknown" ? "text-gray-400" : "text-amber-600"
      }`} />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="text-sm font-medium text-gray-800">{label}</span>
          <span className={`px-1.5 py-0.5 rounded border text-[10px] font-semibold tracking-wide ${badge.cls}`}>
            {badge.text}
          </span>
        </div>
        {detail && <div className="text-xs text-gray-500 mt-0.5 break-words">{detail}</div>}
      </div>
    </div>
  );
}

function StepTracker({ completed = [], status }) {
  const failed = status === "failure" || status === "cancelled";
  const [hovered, setHovered] = React.useState(null);
  const activeKey = hovered || (status === "running" ? (STEPS[completed.length] || {}).key : null);
  const activeStep = STEPS.find(s => s.key === activeKey);

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-1 flex-wrap">
        {STEPS.map((step, i) => {
          const done = completed.includes(step.key);
          const isLast = i === STEPS.length - 1;
          const inProgress = !done && completed.length === i && !failed && status === "running";
          const isFailed = failed && i === completed.length;
          return (
            <div key={step.key} className="flex items-center gap-1">
              <div
                title={step.desc}
                onMouseEnter={() => setHovered(step.key)}
                onMouseLeave={() => setHovered(null)}
                className={`flex items-center gap-1 px-2 py-1 rounded text-xs font-medium cursor-default ${
                  done       ? "bg-green-100 text-green-800" :
                  inProgress ? "bg-blue-100 text-blue-700" :
                  isFailed   ? "bg-red-100 text-red-700" :
                               "bg-gray-100 text-gray-400"
                }`}>
                {done       ? <CheckCircle2 className="w-3 h-3" /> :
                 inProgress ? <Loader2 className="w-3 h-3 animate-spin" /> :
                 isFailed   ? <XCircle className="w-3 h-3" /> :
                              <Clock className="w-3 h-3" />}
                {step.label}
              </div>
              {!isLast && <div className="text-gray-300 text-xs">›</div>}
            </div>
          );
        })}
      </div>
      {activeStep && (
        <div className="text-xs text-gray-500 bg-gray-50 border border-gray-200 rounded px-3 py-1.5 max-w-2xl">
          <span className="font-medium text-gray-700">{activeStep.label}:</span> {activeStep.desc}
        </div>
      )}
    </div>
  );
}

const STATUS_COLOR = {
  success:   "bg-green-100 text-green-800 border-green-200",
  failure:   "bg-red-100 text-red-800 border-red-200",
  partial:   "bg-amber-100 text-amber-800 border-amber-200",
  running:   "bg-blue-100 text-blue-800 border-blue-200",
  pending:   "bg-gray-100 text-gray-600 border-gray-200",
  cancelled: "bg-gray-100 text-gray-600 border-gray-200",
};

const FILE_LABELS = {
  view_sql:        "Replication View SQL",
  procedure_sql:   "Loader Procedure SQL",
  registry_json:   "Field Mapping Registry",
  validation_json: "Validation Report",
  enrichment_json: "Enrichment Data",
  erd_json:        "ERD Graph",
  run_summary:     "Run Summary",
};

export default function RunDetailPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [run, setRun] = useState(null);
  const [files, setFiles] = useState([]);
  const [preview, setPreview] = useState(null);
  const [previewLabel, setPreviewLabel] = useState(null);
  const [cancelling, setCancelling] = useState(false);

  const inProgress = run?.status === "pending" || run?.status === "running";

  useEffect(() => {
    let stopped = false;
    const load = () => {
      api.getRun(id).then((r) => { if (!stopped) setRun(r); }).catch(() => {});
      api.listRunFiles(id).then((f) => { if (!stopped) setFiles(f); }).catch(() => {});
    };
    load();
    const tid = setInterval(() => { if (!stopped) load(); }, 3000);
    return () => { stopped = true; clearInterval(tid); };
  }, [id]);

  function handleCancel() {
    setCancelling(true);
    api.cancelRun(id)
      .then(() => api.getRun(id))
      .then((r) => setRun(r))
      .catch((e) => alert(e?.response?.data?.detail || "Could not cancel."))
      .finally(() => setCancelling(false));
  }

  function openPreview(file) {
    if (!["sql", "json"].includes(file.extension)) return;
    fetch(api.fileUrl(file.path))
      .then((r) => r.text())
      .then((t) => { setPreview(t); setPreviewLabel(FILE_LABELS[file.label] || file.label); });
  }

  if (!run) {
    return (
      <div className="flex items-center gap-2 text-gray-500 mt-8">
        <Loader2 className="w-5 h-5 animate-spin" /> Loading run…
      </div>
    );
  }

  const v = run.validation_summary;
  const reg = run.registry_summary;

  // The GL-coupling advisory is emitted as a note by registry_validator.py —
  // surface it as its own badge instead of leaving it buried in an array.
  const glNote = (reg?.notes || []).find((n) => /\bGL\b/i.test(String(n))) || null;

  return (
    <div className="space-y-6 max-w-5xl">

      {/* Header */}
      <div>
        <Link to="/runs" className="inline-flex items-center gap-1 text-sm text-forge-600 hover:underline mb-2">
          <ChevronLeft className="w-4 h-4" /> All runs
        </Link>
        <div className="flex items-center gap-3 flex-wrap">
          <h1 className="text-2xl font-semibold font-mono">{run.run_id}</h1>
          <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border text-xs font-medium ${STATUS_COLOR[run.status] || STATUS_COLOR.pending}`}>
            {inProgress && <Loader2 className="w-3 h-3 animate-spin" />}
            {run.status}
          </span>
          {inProgress && (
            <button
              onClick={handleCancel}
              disabled={cancelling}
              className="inline-flex items-center gap-1.5 px-3 py-1 text-sm rounded-md border border-red-300 text-red-700 bg-red-50 hover:bg-red-100 disabled:opacity-50 transition"
            >
              {cancelling ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <span>■</span>}
              Stop run
            </button>
          )}
          {!inProgress && (
            <button
              onClick={() => navigate("/generate")}
              className="inline-flex items-center gap-1.5 px-3 py-1 text-sm rounded-md border border-forge-300 text-forge-700 bg-forge-50 hover:bg-forge-100 transition"
            >
              ↩ New generation
            </button>
          )}
        </div>
        <div className="text-sm text-gray-500 mt-1">
          Module <b>{run.module}</b>
          {run.object_name && <> · <span className="font-mono text-xs">{run.object_name}</span></>}
          {run.duration_seconds != null && <> · {run.duration_seconds.toFixed(1)}s</>}
        </div>
      </div>

      {/* Step tracker */}
      <StepTracker completed={run.steps_completed || []} status={run.status} />


      {/* Live log stream */}
      <section>
        <h2 className="text-base font-semibold mb-2">Live pipeline log</h2>
        <LiveLog runId={id} running={inProgress} />
      </section>

      {/* Banners */}
      {inProgress && (
        <div className="bg-blue-50 border border-blue-200 rounded-md px-4 py-3 text-sm text-blue-800 flex items-center gap-2">
          <Loader2 className="w-4 h-4 animate-spin" />
          Pipeline running — page polls every 3 seconds. Click Stop run to cancel.
        </div>
      )}
      {run.status === "cancelled" && (
        <div className="bg-gray-50 border border-gray-200 rounded-md px-4 py-3 text-sm text-gray-700 flex items-center gap-2">
          <XCircle className="w-4 h-4" /> Run cancelled. Go to Generate to start a new one.
        </div>
      )}
      {run.error && run.status !== "cancelled" && (
        <div className="bg-red-50 border border-red-200 rounded-md px-4 py-3 text-sm text-red-800">
          <div className="font-semibold flex items-center gap-1 mb-1">
            <XCircle className="w-4 h-4" /> Pipeline error
          </div>
          {/* Readable sentence only — the full text stays behind a disclosure
              so a stack trace is never the first thing the user sees. */}
          <div className="break-words">{readableMessage(run.error, "The pipeline reported an error.")}</div>
          {String(run.error).trim() !== readableMessage(run.error, "") && (
            <details className="mt-2">
              <summary className="cursor-pointer text-xs opacity-80 hover:opacity-100">
                Show full error text
              </summary>
              <pre className="whitespace-pre-wrap text-xs font-mono mt-1 max-h-48 overflow-y-auto">
                {run.error}
              </pre>
            </details>
          )}
        </div>
      )}

      {/* Validation */}
      {v && (
        <section>
          <div className="flex items-center gap-3 mb-2 flex-wrap">
            <h2 className="text-base font-semibold">Validation</h2>
            <span className={`px-2 py-0.5 rounded border text-xs font-semibold ${
              v.passed
                ? "bg-green-100 text-green-800 border-green-200"
                : "bg-amber-100 text-amber-800 border-amber-200"
            }`}>
              {v.passed ? "ALL CHECKS PASSED" : "ISSUES FOUND"}
            </span>
          </div>

          <div className="grid sm:grid-cols-2 gap-2">
            <CheckRow
              label="NOEXEC parse"
              state={badgeState(v.noexec_ok)}
              detail={
                v.noexec_ok
                  ? "The generated view parsed on the live SQL Server."
                  : "SQL Server rejected the view during SET NOEXEC ON parsing."
              }
            />
            <CheckRow
              label="Column coverage"
              state={
                v.coverage_ok ? "pass"
                  : (v.coverage_percent ?? 0) > 0 ? "partial" : "fail"
              }
              detail={
                `${(v.coverage_percent ?? 0).toFixed(0)}% of required columns present` +
                ((v.missing_columns ?? []).length
                  ? ` · ${v.missing_columns.length} missing`
                  : "")
              }
            />
            <CheckRow
              label="Registry cross-validation"
              state={badgeState(reg?.aligned)}
              detail={
                reg
                  ? `${reg.aliases_in_registry ?? 0} registry aliases vs ` +
                    `${reg.aliases_in_sql ?? 0} in SQL` +
                    ((reg.missing_from_sql ?? []).length
                      ? ` · ${reg.missing_from_sql.length} missing from SQL`
                      : "")
                  : "No registry report was produced for this run."
              }
            />
            <CheckRow
              label="View name"
              state={badgeState(v.view_name_ok)}
              detail={
                v.view_name_ok
                  ? `Emitted exactly ${v.required_view_name || v.emitted_view_name || "the requested name"}.`
                  : `Required ${v.required_view_name || "(unresolved)"}, got ${v.emitted_view_name || "no CREATE VIEW statement"}.`
              }
            />
            <CheckRow
              label="GL coupling"
              state={glNote ? "warn" : (reg ? "pass" : "unknown")}
              detail={glNote || (reg ? "No GL-coupling advisory raised." : "No registry report available.")}
            />
            <CheckRow
              label="Type safety"
              state={badgeState(v.type_safety_ok)}
              detail={
                v.type_safety_ok
                  ? "No unsafe numeric/string concatenation detected."
                  : "Unsafe concatenation found — see findings below."
              }
            />
          </div>

          {(v.missing_columns ?? []).length > 0 && (
            <div className="mt-3 bg-amber-50 border border-amber-200 rounded-md p-3 text-sm">
              <div className="flex items-center gap-1 font-medium text-amber-800 mb-1">
                <AlertTriangle className="w-4 h-4" /> Missing required columns
              </div>
              <div className="font-mono text-xs text-amber-700 flex flex-wrap gap-1">
                {v.missing_columns.map((c) => (
                  <span key={c} className="bg-amber-100 px-1.5 py-0.5 rounded">{c}</span>
                ))}
              </div>
            </div>
          )}
        </section>
      )}

      {/* Artefacts */}
      <section>
        <h2 className="text-base font-semibold mb-2">Artefacts</h2>
        <div className="bg-white border border-forge-200 rounded-lg divide-y divide-forge-100">
          {files.length === 0 && (
            <div className="p-4 text-sm text-gray-500">
              {inProgress ? "Artefacts will appear as each step completes." : "No artefacts produced."}
            </div>
          )}
          {files.map((f) => {
            const previewable = ["sql", "json"].includes(f.extension);
            return (
              <div key={f.label} className="flex items-center justify-between px-4 py-3 text-sm">
                <div className="flex items-center gap-2 min-w-0">
                  <FileText className="w-4 h-4 text-forge-400 shrink-0" />
                  <span className="font-medium">{FILE_LABELS[f.label] || f.label}</span>
                  <span className="text-gray-400 font-mono text-xs truncate hidden sm:block">{f.filename}</span>
                </div>
                <div className="flex items-center gap-3 shrink-0 ml-2">
                  <span className="text-gray-400 text-xs">{(f.size_bytes / 1024).toFixed(1)} KB</span>
                  {previewable && (
                    <button onClick={() => openPreview(f)}
                      className="text-xs px-2 py-1 text-forge-600 hover:bg-forge-50 rounded">
                      Preview
                    </button>
                  )}
                  <a href={api.fileUrl(f.path)} download
                    className="inline-flex items-center gap-1 text-xs px-2 py-1 text-forge-600 hover:bg-forge-50 rounded">
                    <Download className="w-3 h-3" /> Download
                  </a>
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* Preview panel */}
      {preview && (
        <section>
          <div className="flex items-center justify-between mb-2">
            <h2 className="text-base font-semibold">{previewLabel}</h2>
            <button onClick={() => setPreview(null)} className="text-sm text-gray-400 hover:text-gray-700">✕ Close</button>
          </div>
          <pre className="bg-gray-900 text-green-200 rounded-lg p-4 text-xs font-mono overflow-x-auto max-h-96 whitespace-pre">
            {preview}
          </pre>
        </section>
      )}
    </div>
  );
}

function StatCard({ label, value, ok }) {
  return (
    <div className="bg-white border border-forge-200 rounded-lg p-3">
      <div className="text-xs uppercase tracking-wide text-gray-500">{label}</div>
      <div className={`mt-1 text-lg font-semibold flex items-center gap-1.5 ${ok ? "text-green-700" : "text-amber-700"}`}>
        {ok ? <CheckCircle2 className="w-4 h-4" /> : <AlertTriangle className="w-4 h-4" />}
        {value}
      </div>
    </div>
  );
}

function LiveLog({ runId, running }) {
  const [lines, setLines] = React.useState([]);
  const [loading, setLoading] = React.useState(false);
  const [copied, setCopied] = React.useState(false);
  const bottomRef = React.useRef(null);
  const autoScroll = React.useRef(true);

  // ── While running: stream via SSE ──────────────────────────────────
  React.useEffect(() => {
    if (!running) return;
    setLines([]);
    autoScroll.current = true;
    const evtSrc = new EventSource(`/api/runs/${runId}/logs`);
    evtSrc.onmessage = (e) => {
      if (e.data && e.data.trim()) {
        setLines((prev) => [...prev.slice(-500), e.data]);
      }
    };
    evtSrc.onerror = () => evtSrc.close();
    return () => evtSrc.close();
  }, [runId, running]);

  // ── When run completes (or on revisit): load saved log file ────────
  React.useEffect(() => {
    if (running) return;
    setLoading(true);
    api.getRunLogFile(runId)
      .then((data) => {
        if (data.lines && data.lines.length > 0) {
          setLines(data.lines);
        }
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [runId, running]);

  // ── Auto-scroll to bottom ──────────────────────────────────────────
  React.useEffect(() => {
    if (autoScroll.current) {
      bottomRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [lines]);

  function lineClass(line) {
    if (line.includes("ERROR") || line.includes("FAILED")) return "text-red-400";
    if (line.includes("WARNING") || line.includes("warn")) return "text-amber-400";
    if (line.includes("Step") && line.includes("/7")) return "text-green-300 font-semibold";
    if (line.includes("RAG:") || line.includes("GEN:")) return "text-blue-300";
    return "text-gray-300";
  }

  function copyLog() {
    const text = lines.join("\n");
    navigator.clipboard.writeText(text).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  }

  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between">
        <span className="text-xs text-gray-500">
          {running ? "Streaming live..." : `${lines.length} log lines`}
        </span>
        <div className="flex items-center gap-3">
          <button
            onClick={copyLog}
            disabled={lines.length === 0}
            className="text-xs text-gray-400 hover:text-gray-200 disabled:opacity-30 disabled:cursor-not-allowed"
          >
            {copied ? "✓ Copied" : "⧉ Copy"}
          </button>
          <button
            onClick={() => { autoScroll.current = true; bottomRef.current?.scrollIntoView({ behavior: "smooth" }); }}
            className="text-xs text-gray-400 hover:text-gray-200"
          >
            ↓ Scroll to bottom
          </button>
        </div>
      </div>
      <div
        className="bg-gray-900 rounded-lg px-4 py-3 text-xs font-mono overflow-y-auto max-h-96"
        onScroll={(e) => {
          const el = e.currentTarget;
          autoScroll.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
        }}
      >
        {loading && (
          <div className="text-gray-500">Loading log...</div>
        )}
        {!loading && lines.length === 0 && (
          <div className="text-gray-500">
            {running ? "Waiting for pipeline to start..." : "No log available for this run."}
          </div>
        )}
        {lines.map((line, i) => (
          <div key={i} className={lineClass(line)}>{line}</div>
        ))}
        <div ref={bottomRef} />
      </div>
    </div>
  );
}