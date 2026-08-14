import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { Loader2, RefreshCw } from "lucide-react";

const STATUS_STYLE = {
  success: "bg-green-100 text-green-800 border-green-200",
  failure: "bg-red-100 text-red-800 border-red-200",
  partial: "bg-amber-100 text-amber-800 border-amber-200",
  running: "bg-blue-100 text-blue-800 border-blue-200",
  pending: "bg-gray-100 text-gray-600 border-gray-200",
};

// The seven pipeline steps, in order, matched to the step keys the backend
// pushes into steps_completed. Used to render live "n/7" progress.
const PIPELINE_STEPS = [
  "db_connect",
  "schema_ingest",
  "schema_graph",
  "enrichment",
  "generation",
  "validation",
  "packaging",
];
const TOTAL_STEPS = 7;

// Format a duration in seconds as "Xh Ym Zs" / "Ym Zs" / "Z.z s".
function formatDuration(seconds) {
  if (seconds == null) return "—";
  if (seconds < 60) return `${seconds.toFixed(1)}s`;
  const s = Math.floor(seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  if (h > 0) return `${h}h ${m}m ${sec}s`;
  return `${m}m ${sec}s`;
}

// Live elapsed time for a still-running job, from started_at to now.
function elapsedSince(startedAt) {
  const start = new Date(startedAt).getTime();
  if (isNaN(start)) return null;
  return (Date.now() - start) / 1000;
}

function formatEndTime(finishedAt) {
  if (!finishedAt) return "—";
  const d = new Date(finishedAt);
  if (isNaN(d.getTime())) return "—";
  return d.toLocaleString();
}

export default function RunsPage() {
  const [runs, setRuns] = useState([]);
  const [loading, setLoading] = useState(true);
  const [module, setModule] = useState("");
  // ticks once a second so the live elapsed clock on running rows updates
  const [, setTick] = useState(0);

  useEffect(() => {
    let cancelled = false;
    const load = () =>
      api.listRuns(module || undefined)
        .then((data) => { if (!cancelled) { setRuns(data); setLoading(false); } })
        .catch(() => { if (!cancelled) setLoading(false); });
    setLoading(true);
    load();
    const id = setInterval(load, 4000);
    return () => { cancelled = true; clearInterval(id); };
  }, [module]);

  // 1-second clock so running rows show a live elapsed timer
  useEffect(() => {
    const id = setInterval(() => setTick((t) => t + 1), 1000);
    return () => clearInterval(id);
  }, []);

  const hasActive = runs.some((r) => r.status === "running" || r.status === "pending");

  return (
    <div>
      <div className="flex items-center justify-between mb-4">
        <div className="flex items-center gap-3">
          <h1 className="text-2xl font-semibold">Pipeline runs</h1>
          {hasActive && <Loader2 className="w-4 h-4 animate-spin text-blue-500" title="Run in progress" />}
        </div>
        <div className="flex items-center gap-2">
          <select
            value={module}
            onChange={(e) => setModule(e.target.value)}
            className="border border-forge-200 rounded px-2 py-1 text-sm"
          >
            <option value="">All modules</option>
            <option value="AP">AP</option>
            <option value="AR">AR</option>
            <option value="GL">GL</option>
          </select>
          <button
            onClick={() => setLoading(true)}
            className="p-1.5 text-gray-500 hover:text-forge-700 rounded hover:bg-forge-50"
            title="Refresh"
          >
            <RefreshCw className="w-4 h-4" />
          </button>
        </div>
      </div>

      <div className="bg-white border border-forge-200 rounded-lg overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-forge-50 text-forge-700 text-left">
            <tr>
              <th className="px-4 py-3 font-medium">Run ID</th>
              <th className="px-4 py-3 font-medium">Module</th>
              <th className="px-4 py-3 font-medium">Status</th>
              <th className="px-4 py-3 font-medium">Progress</th>
              <th className="px-4 py-3 font-medium hidden sm:table-cell">Started</th>
              <th className="px-4 py-3 font-medium hidden md:table-cell">Ended</th>
              <th className="px-4 py-3 font-medium">Duration</th>
              <th className="px-4 py-3 font-medium">Coverage</th>
            </tr>
          </thead>
          <tbody>
            {loading && runs.length === 0 && (
              <tr><td colSpan={8} className="px-4 py-8 text-center text-gray-400">
                <Loader2 className="w-5 h-5 animate-spin inline mr-2" />Loading…
              </td></tr>
            )}
            {!loading && runs.length === 0 && (
              <tr><td colSpan={8} className="px-4 py-8 text-center text-gray-400">
                No runs yet. Trigger one from the Generate page.
              </td></tr>
            )}
            {runs.map((r) => {
              const isActive = r.status === "running" || r.status === "pending";
              const stepsDone = Array.isArray(r.steps_completed) ? r.steps_completed.length : 0;
              // For a running job, show live elapsed; for finished, show recorded duration
              const durationDisplay = isActive
                ? formatDuration(elapsedSince(r.started_at))
                : formatDuration(r.duration_seconds);
              return (
                <tr key={r.run_id} className="border-t border-forge-100 hover:bg-forge-50/50">
                  <td className="px-4 py-3 font-mono">
                    <Link to={`/runs/${r.run_id}`} className="text-forge-600 hover:underline">
                      {r.run_id}
                    </Link>
                  </td>
                  <td className="px-4 py-3">
                    <span className="font-mono text-xs bg-forge-100 text-forge-700 px-1.5 py-0.5 rounded">
                      {r.module}
                    </span>
                  </td>
                  <td className="px-4 py-3">
                    <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border text-xs font-medium ${STATUS_STYLE[r.status] || STATUS_STYLE.pending}`}>
                      {isActive && <Loader2 className="w-3 h-3 animate-spin" />}
                      {r.status}
                    </span>
                  </td>
                  <td className="px-4 py-3">
                    <StepProgress done={stepsDone} active={isActive} status={r.status} />
                  </td>
                  <td className="px-4 py-3 text-gray-500 hidden sm:table-cell text-xs">
                    {new Date(r.started_at).toLocaleString()}
                  </td>
                  <td className="px-4 py-3 text-gray-500 hidden md:table-cell text-xs">
                    {formatEndTime(r.finished_at)}
                  </td>
                  <td className={`px-4 py-3 text-xs ${isActive ? "text-blue-600 font-medium" : "text-gray-500"}`}>
                    {durationDisplay}
                  </td>
                  <td className="px-4 py-3">
                    {r.validation_summary?.coverage_percent != null ? (
                      <CoverageBar pct={r.validation_summary.coverage_percent} />
                    ) : "—"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function StepProgress({ done, active, status }) {
  // For finished runs, show final step count; for active, show live progress.
  const pct = Math.min(100, Math.round((done / TOTAL_STEPS) * 100));
  const color =
    status === "failure" ? "bg-red-400" :
    status === "success" ? "bg-green-500" :
    "bg-blue-500";
  return (
    <div className="flex items-center gap-2 min-w-[7rem]">
      <div className="w-16 bg-gray-200 rounded-full h-1.5">
        <div className={`${color} h-1.5 rounded-full transition-all`} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-xs text-gray-600 tabular-nums">
        {done}/{TOTAL_STEPS}{active ? "…" : ""}
      </span>
    </div>
  );
}

function CoverageBar({ pct }) {
  const pct_ = Math.min(100, Math.max(0, pct));
  const color = pct_ >= 100 ? "bg-green-500" : pct_ >= 80 ? "bg-amber-400" : "bg-red-400";
  return (
    <div className="flex items-center gap-2">
      <div className="w-20 bg-gray-200 rounded-full h-1.5">
        <div className={`${color} h-1.5 rounded-full`} style={{ width: `${pct_}%` }} />
      </div>
      <span className="text-xs text-gray-600">{pct_.toFixed(0)}%</span>
    </div>
  );
}
