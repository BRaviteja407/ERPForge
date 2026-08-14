import { useEffect, useMemo, useState } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown, Search } from "lucide-react";
import { api, describeError, fetchArtefact } from "../api/client";
import { EmptyState, ErrorState, LoadingState } from "../components/Common/States";

/**
 * Field mapping registry browser.
 *
 * Mapping coverage is the project's primary evaluation metric, so it is the
 * headline number on this page rather than something you infer by scrolling —
 * a 0% result has to be impossible to miss.
 */

const FILTERS = [
  { id: "all", label: "All" },
  { id: "mapped", label: "Mapped" },
  { id: "unmapped", label: "Unmapped" },
];

const SORTS = {
  confidence: (a, b) => (a.confidence ?? 0) - (b.confidence ?? 0),
  source: (a, b) => String(a.d365_source ?? "").localeCompare(String(b.d365_source ?? "")),
  alias: (a, b) => String(a.view_alias ?? "").localeCompare(String(b.view_alias ?? "")),
  slt: (a, b) => String(a.slt_field ?? "").localeCompare(String(b.slt_field ?? "")),
};

function hasMapping(m) {
  const v = m?.slt_field;
  return Boolean(v) && v !== "null" && v !== "None";
}

function confidenceTone(c) {
  if (!Number.isFinite(c)) return "bg-gray-100 text-gray-500";
  if (c >= 0.75) return "bg-green-100 text-green-800";
  if (c >= 0.5) return "bg-amber-100 text-amber-800";
  return "bg-gray-100 text-gray-600";
}

function CoverageHeadline({ total, mapped }) {
  const pct = total > 0 ? Math.round((mapped / total) * 100) : 0;
  const zero = mapped === 0;
  const tone = zero
    ? "border-red-300 bg-red-50"
    : pct >= 50
      ? "border-green-300 bg-green-50"
      : "border-amber-300 bg-amber-50";
  const num = zero ? "text-red-700" : pct >= 50 ? "text-green-700" : "text-amber-700";

  return (
    <div className={`border rounded-lg px-4 py-3 ${tone}`}>
      <div className="flex items-baseline gap-3 flex-wrap">
        <span className={`text-3xl font-semibold tabular-nums ${num}`}>{pct}%</span>
        <span className="text-sm text-gray-700">
          <b className="tabular-nums">{mapped.toLocaleString()}</b> of{" "}
          <b className="tabular-nums">{total.toLocaleString()}</b> columns carry an SLT/SAP mapping
        </span>
      </div>
      <div className="mt-2 h-1.5 w-full rounded-full bg-white/70 overflow-hidden">
        <div
          className={`h-full rounded-full ${zero ? "bg-red-400" : pct >= 50 ? "bg-green-500" : "bg-amber-500"}`}
          style={{ width: `${Math.max(pct, zero ? 0 : 2)}%` }}
        />
      </div>
      {zero && (
        <div className="text-xs text-red-700 mt-2">
          No mappings were produced. Registry coverage is the primary evaluation metric,
          so this run cannot substantiate the enrichment claims — check the run log for
          JSON parse-failure warnings during the enrichment stage.
        </div>
      )}
    </div>
  );
}

function SortHeader({ label, column, sortKey, sortDir, onSort, align = "left" }) {
  const active = sortKey === column;
  const Icon = !active ? ArrowUpDown : sortDir === "asc" ? ArrowUp : ArrowDown;
  return (
    <th className={`py-1.5 px-2 text-${align} font-medium`}>
      <button
        onClick={() => onSort(column)}
        className={`inline-flex items-center gap-1 hover:text-forge-700 transition ${
          active ? "text-forge-700" : "text-gray-500"
        }`}
      >
        {label}
        <Icon className="w-3 h-3" />
      </button>
    </th>
  );
}

export default function RegistryPage() {
  const [runs, setRuns] = useState(null);
  const [runsError, setRunsError] = useState(null);

  const [activeRun, setActiveRun] = useState(null);
  const [registry, setRegistry] = useState(null);
  const [registryError, setRegistryError] = useState(null);
  const [loadingRegistry, setLoadingRegistry] = useState(false);
  const [activePath, setActivePath] = useState(null);

  const [filter, setFilter] = useState("all");
  const [query, setQuery] = useState("");
  const [sortKey, setSortKey] = useState("confidence");
  const [sortDir, setSortDir] = useState("desc");

  useEffect(() => {
    let stopped = false;
    api.listRuns()
      .then((data) => { if (!stopped) { setRuns(data || []); setRunsError(null); } })
      .catch((e) => { if (!stopped) { setRuns([]); setRunsError(describeError(e, "Could not load the run list.")); } });
    return () => { stopped = true; };
  }, []);

  async function loadRegistry(run) {
    setActiveRun(run);
    setLoadingRegistry(true);
    setRegistry(null);
    setRegistryError(null);
    setActivePath(null);
    try {
      const files = await api.listRunFiles(run.run_id);
      const regFile = (files || []).find((f) => f.label === "registry_json");
      if (!regFile) {
        setRegistryError("This run has no registry artefact — it may have failed before generation.");
        return;
      }
      setActivePath(regFile.path);
      const data = await fetchArtefact(regFile.path);
      setRegistry(data);
    } catch (e) {
      setRegistryError(describeError(e, "Could not load this run's registry."));
    } finally {
      setLoadingRegistry(false);
    }
  }

  function onSort(column) {
    if (sortKey === column) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(column);
      setSortDir(column === "confidence" ? "desc" : "asc");
    }
  }

  const allMappings = useMemo(
    () => (Array.isArray(registry?.mappings) ? registry.mappings : []),
    [registry],
  );
  const mappedCount = useMemo(() => allMappings.filter(hasMapping).length, [allMappings]);

  const visible = useMemo(() => {
    let rows = allMappings;
    if (filter === "mapped") rows = rows.filter(hasMapping);
    if (filter === "unmapped") rows = rows.filter((m) => !hasMapping(m));
    const q = query.trim().toLowerCase();
    if (q) {
      rows = rows.filter((m) =>
        [m.d365_source, m.view_alias, m.slt_field, m.sap_target]
          .some((v) => String(v ?? "").toLowerCase().includes(q)),
      );
    }
    const cmp = SORTS[sortKey] || SORTS.confidence;
    const sorted = [...rows].sort(cmp);
    return sortDir === "desc" ? sorted.reverse() : sorted;
  }, [allMappings, filter, query, sortKey, sortDir]);

  return (
    <div className="grid grid-cols-12 gap-4 h-[calc(100vh-9rem)]">
      {/* Run picker */}
      <div className="col-span-4 bg-white border border-forge-200 rounded-lg overflow-y-auto">
        <div className="p-3 text-sm font-medium border-b border-forge-200 sticky top-0 bg-white">
          Runs
        </div>
        {runs === null && <LoadingState label="Loading runs…" />}
        {runsError && <ErrorState className="m-3" message={runsError} />}
        {runs !== null && !runsError && runs.length === 0 && (
          <EmptyState
            title="No runs yet"
            hint="Generate objects first — each run writes a field mapping registry you can inspect here."
          />
        )}
        {(runs || []).map((r) => (
          <button
            key={r.run_id}
            onClick={() => loadRegistry(r)}
            className={`w-full text-left px-3 py-2 text-sm border-b border-forge-50 transition ${
              activeRun?.run_id === r.run_id ? "bg-forge-50" : "hover:bg-forge-50"
            }`}
          >
            <div className="font-mono">{r.run_id}</div>
            <div className="text-xs text-gray-500">{r.module} · {r.status}</div>
          </button>
        ))}
      </div>

      {/* Registry viewer */}
      <div className="col-span-8 bg-white border border-forge-200 rounded-lg overflow-hidden flex flex-col">
        <div className="p-3 text-sm border-b border-forge-200 flex items-center justify-between gap-2 flex-wrap">
          <span className="font-medium">Field mapping registry</span>
          {activePath && (
            <span className="font-mono text-xs text-gray-500 truncate max-w-[60%]">{activePath}</span>
          )}
        </div>

        <div className="flex-1 overflow-y-auto p-3">
          {!activeRun && !loadingRegistry && (
            <EmptyState
              title="Select a run"
              hint="Pick a run on the left to inspect the columns it mapped to SLT/SAP fields."
            />
          )}
          {loadingRegistry && <LoadingState label="Loading registry…" />}
          {registryError && (
            <ErrorState
              message={registryError}
              suggestion="Open the run detail to see whether generation completed."
            />
          )}

          {registry && !registryError && (
            <div className="space-y-3">
              <CoverageHeadline total={allMappings.length} mapped={mappedCount} />

              <div className="flex items-center gap-2 flex-wrap">
                <div className="inline-flex rounded-md border border-forge-200 overflow-hidden">
                  {FILTERS.map((f) => {
                    const count =
                      f.id === "all" ? allMappings.length :
                      f.id === "mapped" ? mappedCount :
                      allMappings.length - mappedCount;
                    return (
                      <button
                        key={f.id}
                        onClick={() => setFilter(f.id)}
                        className={`px-2.5 py-1 text-xs transition ${
                          filter === f.id
                            ? "bg-forge-600 text-white"
                            : "bg-white text-gray-600 hover:bg-forge-50"
                        }`}
                      >
                        {f.label}
                        <span className="ml-1 tabular-nums opacity-70">{count}</span>
                      </button>
                    );
                  })}
                </div>

                <div className="relative flex-1 min-w-[180px]">
                  <Search className="w-3.5 h-3.5 text-gray-400 absolute left-2 top-1/2 -translate-y-1/2" />
                  <input
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    placeholder="Filter by column, alias, SLT field or SAP target…"
                    className="w-full border border-forge-200 rounded-md pl-7 pr-2 py-1 text-xs focus:outline-none focus:ring-2 focus:ring-forge-400"
                  />
                </div>
              </div>

              {allMappings.length === 0 ? (
                <EmptyState
                  title="This registry contains no mappings"
                  hint="Enrichment produced nothing to record. Check the enrichment stage in the run log."
                />
              ) : visible.length === 0 ? (
                <EmptyState
                  title="No rows match the current filter"
                  hint="Clear the search box or switch back to All."
                />
              ) : (
                <>
                  <div className="text-xs text-gray-500">
                    Showing {visible.length.toLocaleString()} of {allMappings.length.toLocaleString()} rows
                  </div>
                  <table className="w-full text-xs">
                    <thead className="text-gray-500 sticky top-0 bg-white border-b border-forge-100">
                      <tr>
                        <SortHeader label="D365 source" column="source" sortKey={sortKey} sortDir={sortDir} onSort={onSort} />
                        <SortHeader label="View alias" column="alias" sortKey={sortKey} sortDir={sortDir} onSort={onSort} />
                        <SortHeader label="SLT field" column="slt" sortKey={sortKey} sortDir={sortDir} onSort={onSort} />
                        <th className="py-1.5 px-2 text-left font-medium text-gray-500">SAP target</th>
                        <SortHeader label="Conf." column="confidence" sortKey={sortKey} sortDir={sortDir} onSort={onSort} align="right" />
                      </tr>
                    </thead>
                    <tbody>
                      {visible.map((m, i) => {
                        const mapped = hasMapping(m);
                        return (
                          <tr
                            key={`${m.d365_source}-${i}`}
                            className={`border-t border-forge-50 ${mapped ? "" : "bg-gray-50/60"}`}
                          >
                            <td className="py-1 px-2 font-mono">{m.d365_source || "—"}</td>
                            <td className="py-1 px-2 font-mono">{m.view_alias || "—"}</td>
                            <td className="py-1 px-2 font-mono">
                              {mapped ? m.slt_field : <span className="text-gray-400">unmapped</span>}
                            </td>
                            <td className="py-1 px-2 font-mono">
                              {mapped ? (m.sap_target || "—") : <span className="text-gray-400">—</span>}
                            </td>
                            <td className="py-1 px-2 text-right">
                              <span className={`inline-block px-1.5 py-0.5 rounded tabular-nums ${confidenceTone(m.confidence)}`}>
                                {Number.isFinite(m.confidence) ? `${(m.confidence * 100).toFixed(0)}%` : "—"}
                              </span>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
