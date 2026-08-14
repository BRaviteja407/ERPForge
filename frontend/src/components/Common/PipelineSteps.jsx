import { useState } from "react";
import { CheckCircle2, Clock, Loader2, XCircle } from "lucide-react";

/**
 * The eight pipeline stages, in the order the coordinator runs them. The `key`
 * values are exactly what the backend pushes into `steps_completed` and
 * reports as `current_step`.
 */
export const PIPELINE_STEPS = [
  {
    key: "llm_preflight",
    label: "Check LLM",
    desc: "Verifies the Ollama server is reachable and the configured model has been pulled, before any expensive work starts.",
  },
  {
    key: "db_connect",
    label: "Connect to D365",
    desc: "Opens the shared pyodbc connection to the D365 F&O SQL Server and verifies liveness with SELECT 1.",
  },
  {
    key: "schema_ingest",
    label: "Ingest schema",
    desc: "Agent 1 — reads INFORMATION_SCHEMA, applies prefix/suffix fuzzy table matching, and builds the raw schema for the module.",
  },
  {
    key: "schema_graph",
    label: "Build graph + ERD",
    desc: "Agent 2 — builds a NetworkX directed graph from FK relationships, computes BFS join paths, and writes the ERD JSON.",
  },
  {
    key: "enrichment",
    label: "RAG enrichment",
    desc: "Agent 3 — one LLM call per table, enriching every column with business meaning and its /1LT/CF_E_* SLT mapping. This is the slowest stage.",
  },
  {
    key: "generation",
    label: "Generate T-SQL",
    desc: "Agent 4 — sends the enriched schema, join paths and SLT targets to the LLM to produce the replication view, loader procedure and field-mapping registry.",
  },
  {
    key: "validation",
    label: "Validate",
    desc: "Agent 5 — sqlfluff lint, SET NOEXEC ON parse against the live database, required-column coverage, type-safety and execution-plan checks.",
  },
  {
    key: "registry_alignment",
    label: "Registry alignment",
    desc: "Agent 6 — cross-validates the field-mapping registry against the generated SQL and raises the GL coupling warning where relevant.",
  },
];

export const TOTAL_STEPS = PIPELINE_STEPS.length;

export function stepLabel(key) {
  return PIPELINE_STEPS.find((s) => s.key === key)?.label || key || "";
}

/**
 * Resolve every step to "done" | "active" | "failed" | "pending".
 * Driven by `steps_completed` plus `current_step`; when `current_step` is
 * absent (older run records) it falls back to "the first step not yet done".
 */
export function resolveStepStates(completed, currentStep, status) {
  const done = new Set(Array.isArray(completed) ? completed : []);
  const running = status === "running" || status === "pending";
  const broke = status === "failure" || status === "cancelled";
  const firstPending = PIPELINE_STEPS.findIndex((s) => !done.has(s.key));

  return PIPELINE_STEPS.map((step, i) => {
    if (done.has(step.key)) return { ...step, state: "done" };
    if (currentStep && currentStep === step.key) {
      return { ...step, state: broke ? "failed" : "active" };
    }
    if (!currentStep && running && i === firstPending) return { ...step, state: "active" };
    if (broke && i === firstPending) return { ...step, state: "failed" };
    return { ...step, state: "pending" };
  });
}

const STATE_ICON = {
  done: <CheckCircle2 className="w-3.5 h-3.5" />,
  active: <Loader2 className="w-3.5 h-3.5 animate-spin" />,
  failed: <XCircle className="w-3.5 h-3.5" />,
  pending: <Clock className="w-3.5 h-3.5" />,
};

const CHIP_CLASS = {
  done: "bg-green-100 text-green-800",
  active: "bg-blue-100 text-blue-800 ring-1 ring-blue-300",
  failed: "bg-red-100 text-red-700",
  pending: "bg-gray-100 text-gray-400",
};

const ROW_CLASS = {
  done: "border-green-200 bg-green-50",
  active: "border-blue-300 bg-blue-50 ring-1 ring-blue-200",
  failed: "border-red-200 bg-red-50",
  pending: "border-forge-100 bg-white",
};

const ROW_TEXT = {
  done: "text-green-800",
  active: "text-blue-800",
  failed: "text-red-700",
  pending: "text-gray-400",
};

/**
 * layout="chips" — compact single-row breadcrumb (run detail page).
 * layout="rows"  — one labelled row per stage with description (generate page).
 */
export default function StepTracker({
  completed = [],
  currentStep = null,
  status = "pending",
  layout = "chips",
}) {
  const [hovered, setHovered] = useState(null);
  const steps = resolveStepStates(completed, currentStep, status);
  const doneCount = steps.filter((s) => s.state === "done").length;
  const active = steps.find((s) => s.state === "active") || steps.find((s) => s.state === "failed");
  const hoveredStep = steps.find((s) => s.key === hovered);
  const detail = hoveredStep || active;

  if (layout === "rows") {
    return (
      <div className="space-y-2">
        <div className="flex items-center justify-between text-xs">
          <span className="font-medium text-gray-600">
            Step {Math.min(doneCount + (active ? 1 : 0), TOTAL_STEPS)} of {TOTAL_STEPS}
            {active ? ` — ${active.label}` : doneCount === TOTAL_STEPS ? " — all stages complete" : ""}
          </span>
          <span className="text-gray-400 tabular-nums">
            {doneCount}/{TOTAL_STEPS} done
          </span>
        </div>
        <div className="w-full bg-gray-200 rounded-full h-1.5">
          <div
            className={`h-1.5 rounded-full transition-all duration-500 ${
              status === "failure" || status === "cancelled" ? "bg-red-400" :
              doneCount === TOTAL_STEPS ? "bg-green-500" : "bg-blue-500"
            }`}
            style={{ width: `${Math.round((doneCount / TOTAL_STEPS) * 100)}%` }}
          />
        </div>
        <ol className="space-y-1">
          {steps.map((s, i) => (
            <li
              key={s.key}
              className={`flex items-start gap-2.5 border rounded-md px-3 py-2 transition ${ROW_CLASS[s.state]}`}
            >
              <span className={`mt-0.5 shrink-0 ${ROW_TEXT[s.state]}`}>{STATE_ICON[s.state]}</span>
              <div className="min-w-0">
                <div className={`text-sm font-medium flex items-center gap-2 ${ROW_TEXT[s.state]}`}>
                  <span className="tabular-nums text-xs opacity-60">{i + 1}.</span>
                  {s.label}
                  {s.state === "active" && (
                    <span className="text-[10px] uppercase tracking-wide bg-blue-600 text-white px-1.5 py-0.5 rounded">
                      running now
                    </span>
                  )}
                  {s.state === "failed" && (
                    <span className="text-[10px] uppercase tracking-wide bg-red-600 text-white px-1.5 py-0.5 rounded">
                      stopped here
                    </span>
                  )}
                </div>
                {(s.state === "active" || s.state === "failed") && (
                  <div className="text-xs text-gray-600 mt-0.5 leading-relaxed">{s.desc}</div>
                )}
              </div>
            </li>
          ))}
        </ol>
      </div>
    );
  }

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-1 flex-wrap">
        {steps.map((s, i) => (
          <div key={s.key} className="flex items-center gap-1">
            <div
              title={s.desc}
              onMouseEnter={() => setHovered(s.key)}
              onMouseLeave={() => setHovered(null)}
              className={`flex items-center gap-1 px-2 py-1 rounded text-xs font-medium cursor-default ${CHIP_CLASS[s.state]}`}
            >
              {STATE_ICON[s.state]}
              {s.label}
            </div>
            {i < steps.length - 1 && <div className="text-gray-300 text-xs">›</div>}
          </div>
        ))}
      </div>
      {detail && (
        <div className="text-xs text-gray-500 bg-gray-50 border border-gray-200 rounded px-3 py-1.5 max-w-2xl">
          <span className="font-medium text-gray-700">{detail.label}:</span> {detail.desc}
        </div>
      )}
    </div>
  );
}
