import { useCallback, useEffect, useState } from "react";
import ReactFlow, {
  Background, Controls, MiniMap, MarkerType,
  useNodesState, useEdgesState,
} from "reactflow";
import "reactflow/dist/style.css";
import { api } from "../api/client";
import { Loader2 } from "lucide-react";

// ─── Column type detection ────────────────────────────────────────────────────
function detectType(colName, dataType) {
  const n = (colName || "").toUpperCase();
  const t = (dataType || "").toUpperCase();

  if (t.includes("BIT") || n.endsWith("FLAG") || n.startsWith("IS") || n.startsWith("HAS"))
    return "boolean";
  if (t.includes("DATE") || t.includes("TIME") || n.endsWith("DATE") || n.endsWith("TIME") || n.endsWith("AT"))
    return "date";
  if (t.includes("INT") || t.includes("BIGINT") || t.includes("DECIMAL") || t.includes("NUMERIC") || t.includes("FLOAT") || t.includes("REAL") || n === "RECID" || n.endsWith("QTY") || n.endsWith("AMT") || n.endsWith("AMOUNT"))
    return "numeric";
  if (t.includes("NVARCHAR") || t.includes("VARCHAR") || t.includes("CHAR") || t.includes("TEXT") || t.includes("NTEXT"))
    return "text";
  return "generic";
}

// ─── Icon + colour per type per your spec ────────────────────────────────────
// PK  → bi-key-fill        Gold
// FK  → bi-key             Silver/Blue
// text    → bi-type        Blue
// numeric → bi-hash        Green
// date    → bi-calendar3   Red/Orange
// boolean → bi-check2-square Purple
// generic → bi-layout-three-columns Dark Gray
const TYPE_META = {
  pk:      { icon: "bi-key-fill",           color: "#b45309", bg: "#fef3c7", title: "Primary Key" },
  fk:      { icon: "bi-key",                color: "#1d4ed8", bg: "#eff6ff", title: "Foreign Key" },
  text:    { icon: "bi-type",               color: "#1d4ed8", bg: "#f0f9ff", title: "Text / VarChar" },
  numeric: { icon: "bi-hash",               color: "#15803d", bg: "#f0fdf4", title: "Numeric / Integer" },
  date:    { icon: "bi-calendar3",          color: "#c2410c", bg: "#fff7ed", title: "Date / Timestamp" },
  boolean: { icon: "bi-check2-square",      color: "#7c3aed", bg: "#f5f3ff", title: "Boolean" },
  generic: { icon: "bi-layout-three-columns", color: "#4b5563", bg: "#f9fafb", title: "Column" },
};

function colMeta(colName, dataType, isPK, isFK) {
  if (isPK) return TYPE_META.pk;
  if (isFK) return TYPE_META.fk;
  return TYPE_META[detectType(colName, dataType)] || TYPE_META.generic;
}

// ─── Build inline HTML for node label (no React component, crash-proof) ───────
function buildNodeLabel(n, fkColSet, colTypesMap) {
  const pkSet = new Set(n.primary_key || []);
  const cols = n.columns || [];

  // Order: PKs first, FKs next, rest last
  const pkCols = cols.filter((c) => pkSet.has(c));
  const fkCols = cols.filter((c) => !pkSet.has(c) && fkColSet.has(c));
  const normalCols = cols.filter((c) => !pkSet.has(c) && !fkColSet.has(c));
  const ordered = [...pkCols, ...fkCols, ...normalCols];

  const rows = ordered.slice(0, 7).map((c) => {
    const isPK = pkSet.has(c);
    const isFK = fkColSet.has(c);
    const dt = colTypesMap[`${n.id}.${c}`] || "";
    const meta = colMeta(c, dt, isPK, isFK);
    return `<div style="display:flex;align-items:center;gap:5px;padding:2px 8px;background:${meta.bg}">
      <i class="bi ${meta.icon}" style="color:${meta.color};font-size:11px;flex-shrink:0" title="${meta.title}"></i>
      <span style="font-family:monospace;font-size:10px;color:#1f2937;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${c}</span>
    </div>`;
  }).join("");

  const more = ordered.length > 7
    ? `<div style="padding:2px 8px;font-size:9px;color:#9ca3af;font-style:italic;border-top:1px solid #e5e7eb">
        +${ordered.length - 7} more columns
       </div>`
    : "";

  return (
    <div style={{ minWidth: 180, maxWidth: 230, background: "#fff", border: "2px solid #3b82f6", borderRadius: 8, overflow: "hidden", boxShadow: "0 2px 8px rgba(0,0,0,0.1)" }}>
      <div style={{ background: "#1e3a5f", color: "#fff", padding: "6px 10px" }}>
        <div style={{ fontWeight: 700, fontSize: 12, fontFamily: "monospace", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{n.id}</div>
        {n.actual_name && n.actual_name !== n.id && (
          <div style={{ fontSize: 10, color: "#93c5fd", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{n.actual_name}</div>
        )}
        <div style={{ fontSize: 9, color: "#7dd3fc", marginTop: 2 }}>
          {pkCols.length > 0 && `${pkCols.length} PK · `}{fkCols.length > 0 && `${fkCols.length} FK · `}{cols.length} cols
        </div>
      </div>
      <div dangerouslySetInnerHTML={{ __html: rows + more }} />
    </div>
  );
}

// ─── Known D365 logical FK edges ─────────────────────────────────────────────
const KNOWN_EDGES = [
  { source: "VENDTRANS", target: "VENDTABLE", source_column: "ACCOUNTNUM", target_column: "ACCOUNTNUM" },
  { source: "VENDINVOICEJOUR", target: "VENDTABLE", source_column: "INVOICEACCOUNT", target_column: "ACCOUNTNUM" },
  { source: "VENDINVOICETRANS", target: "VENDINVOICEJOUR", source_column: "INVOICEID", target_column: "INVOICEID" },
  { source: "VENDTRANS", target: "COMPANYINFO", source_column: "DATAAREAID", target_column: "DATAAREAID" },
  { source: "VENDINVOICEJOUR", target: "COMPANYINFO", source_column: "DATAAREAID", target_column: "DATAAREAID" },
  { source: "VENDTABLE", target: "COMPANYINFO", source_column: "DATAAREAID", target_column: "DATAAREAID" },
  { source: "CUSTTRANS", target: "CUSTTABLE", source_column: "ACCOUNTNUM", target_column: "ACCOUNTNUM" },
  { source: "CUSTINVOICEJOUR", target: "CUSTTABLE", source_column: "INVOICEACCOUNT", target_column: "ACCOUNTNUM" },
  { source: "CUSTTRANS", target: "COMPANYINFO", source_column: "DATAAREAID", target_column: "DATAAREAID" },
  { source: "CUSTTABLE", target: "COMPANYINFO", source_column: "DATAAREAID", target_column: "DATAAREAID" },
  { source: "GENERALJOURNALACCOUNTENTRY", target: "GENERALJOURNALENTRY", source_column: "GENERALJOURNALENTRY", target_column: "RECID" },
  { source: "GENERALJOURNALACCOUNTENTRY", target: "DIMENSIONATTRIBUTEVALUECOMBINATION", source_column: "LEDGERACCOUNT", target_column: "RECID" },
  { source: "DIMENSIONATTRIBUTEVALUECOMBINATION", target: "MAINACCOUNT", source_column: "MAINACCOUNT", target_column: "RECID" },
  { source: "GENERALJOURNALENTRY", target: "COMPANYINFO", source_column: "SUBLEDGERVOUCHERDATAAREAID", target_column: "DATAAREAID" },
];

function augmentEdges(erd) {
  if (!erd || !erd.nodes) return erd;
  const ids = new Set(erd.nodes.map((n) => n.id));
  const existing = new Set((erd.edges || []).map((e) => `${e.source}|${e.target}`));
  const extra = KNOWN_EDGES.filter(
    (e) => ids.has(e.source) && ids.has(e.target) && !existing.has(`${e.source}|${e.target}`)
  );
  return { ...erd, edges: [...(erd.edges || []), ...extra] };
}

function buildReactFlowData(rawNodes, rawEdges) {
  // FK map: which columns are FK source per table
  const fkMap = {};
  rawEdges.forEach((e) => {
    if (!fkMap[e.source]) fkMap[e.source] = new Set();
    fkMap[e.source].add(e.source_column);
  });

  // Column type map from schema data
  const colTypesMap = {};
  rawNodes.forEach((n) => {
    (n.col_types || []).forEach(({ name, type }) => {
      colTypesMap[`${n.id}.${name}`] = type;
    });
  });

  const cols = Math.min(5, Math.ceil(Math.sqrt(rawNodes.length)));
  const W = 240, H = 270, GX = 70, GY = 60;

  const nodes = rawNodes.map((n, i) => ({
    id: n.id,
    position: { x: (i % cols) * (W + GX), y: Math.floor(i / cols) * (H + GY) },
    data: { label: buildNodeLabel(n, fkMap[n.id] || new Set(), colTypesMap) },
    style: { padding: 0, border: "none", background: "transparent" },
  }));

  const nodeIdSet = new Set(rawNodes.map((n) => n.id));
  const edges = rawEdges
    .filter((e) => nodeIdSet.has(e.source) && nodeIdSet.has(e.target))
    .map((e, i) => ({
      id: `e-${i}`,
      source: e.source,
      target: e.target,
      label: `${e.source_column} → ${e.target_column}`,
      labelStyle: { fontSize: 9, fill: "#1e40af" },
      labelBgStyle: { fill: "#eff6ff", fillOpacity: 0.92 },
      labelBgPadding: [3, 2],
      markerEnd: { type: MarkerType.ArrowClosed, color: "#3b82f6", width: 14, height: 14 },
      style: { stroke: "#3b82f6", strokeWidth: 1.8 },
    }));

  return { nodes, edges };
}

// ─── Main component ───────────────────────────────────────────────────────────
export default function ERDPage() {
  const [erd, setErd] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState(null);

  const [nodes, setNodes, onNodesChange] = useNodesState([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState([]);

  function fetchERD(forceRefresh) {
    setLoading(true);
    setError(null);
    api.getFullERD(forceRefresh)
      .then((data) => setErd(augmentEdges(data)))
      .catch((e) => setError(e?.response?.data?.detail || e.message))
      .finally(() => setLoading(false));
  }

  useEffect(() => { fetchERD(false); }, []);

  useEffect(() => {
    if (!erd) return;
    const filtered = search.trim()
      ? erd.nodes.filter((n) =>
          n.id.toLowerCase().includes(search.toLowerCase()) ||
          (n.actual_name || "").toLowerCase().includes(search.toLowerCase())
        )
      : erd.nodes;
    const { nodes: n, edges: e } = buildReactFlowData(filtered, erd.edges || []);
    setNodes(n);
    setEdges(e);
  }, [erd, search]);

  const onNodeClick = useCallback((_, node) => {
    const raw = erd?.nodes?.find((n) => n.id === node.id);
    setSelected(raw || null);
  }, [erd]);

  const total = erd?.nodes?.length ?? 0;
  const showing = nodes.length;

  return (
    <div className="h-[calc(100vh-7rem)] flex gap-3">

      {/* Graph panel */}
      <div className="flex-1 flex flex-col min-w-0">

        {/* Toolbar */}
        <div className="flex items-center justify-between mb-2 flex-wrap gap-2">
          <div className="flex items-center gap-3">
            <h1 className="text-2xl font-semibold">Full Database ERD</h1>
            {erd && !loading && (
              <span className="text-xs text-gray-500">
                {showing === total
                  ? `${total} tables · ${erd.edges?.length ?? 0} FK relationships`
                  : `${showing}/${total} filtered`}
              </span>
            )}
          </div>
          <div className="flex items-center gap-2">
            <input value={search} onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter tables…"
              className="border border-forge-200 rounded px-2 py-1 text-sm w-40 focus:outline-none focus:ring-1 focus:ring-forge-400" />
            {search && (
              <button onClick={() => setSearch("")} className="text-xs text-gray-500 hover:text-gray-800">✕ Clear</button>
            )}
            <button onClick={() => fetchERD(true)} disabled={loading}
              className="px-3 py-1.5 text-sm border border-forge-300 rounded text-forge-700 hover:bg-forge-50 disabled:opacity-50 flex items-center gap-1.5">
              {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <i className="bi bi-arrow-clockwise" />}
              {loading ? "Scanning…" : "Refresh from DB"}
            </button>
          </div>
        </div>

        {/* Legend */}
        <div className="flex items-center gap-4 mb-2 px-1 text-xs flex-wrap">
          {[
            { icon: "bi-key-fill",            color: "#b45309", label: "Primary Key" },
            { icon: "bi-key",                 color: "#1d4ed8", label: "Foreign Key" },
            { icon: "bi-type",                color: "#1d4ed8", label: "Text" },
            { icon: "bi-hash",                color: "#15803d", label: "Numeric" },
            { icon: "bi-calendar3",           color: "#c2410c", label: "Date" },
            { icon: "bi-check2-square",       color: "#7c3aed", label: "Boolean" },
            { icon: "bi-layout-three-columns",color: "#4b5563", label: "Other" },
          ].map(({ icon, color, label }) => (
            <span key={label} className="flex items-center gap-1 text-gray-600">
              <i className={`bi ${icon}`} style={{ color, fontSize: 12 }} />
              {label}
            </span>
          ))}
          <span className="flex items-center gap-1 text-gray-500 ml-1">
            <span className="inline-block w-5 border-t-2 border-blue-400"></span>
            FK relationship
          </span>
        </div>

        {error && (
          <div className="mb-2 text-sm text-amber-700 bg-amber-50 border border-amber-200 rounded px-3 py-2">
            {error} — Run a generation first, then Refresh from DB.
          </div>
        )}

        <div className="flex-1 bg-white border border-forge-200 rounded-lg overflow-hidden">
          {loading && !erd && (
            <div className="h-full flex flex-col items-center justify-center text-gray-500 gap-3">
              <Loader2 className="w-8 h-8 animate-spin text-forge-400" />
              <div className="text-sm font-medium">Scanning all tables in database…</div>
              <div className="text-xs text-gray-400 text-center max-w-xs">
                Reads INFORMATION_SCHEMA and builds the full FK graph.<br />
                First scan ~30s. Subsequent loads use cache.
              </div>
            </div>
          )}
          {!loading && !erd && !error && (
            <div className="h-full flex flex-col items-center justify-center text-gray-400 gap-3">
              <div className="text-sm">No ERD cached yet.</div>
              <button onClick={() => fetchERD(true)}
                className="px-3 py-1.5 text-sm bg-forge-600 text-white rounded hover:bg-forge-700">
                Scan database now
              </button>
            </div>
          )}
          {erd && nodes.length === 0 && search && (
            <div className="h-full flex items-center justify-center text-gray-400 text-sm">
              No tables match "{search}"
            </div>
          )}
          {erd && nodes.length > 0 && (
            <ReactFlow
              nodes={nodes} edges={edges}
              onNodesChange={onNodesChange} onEdgesChange={onEdgesChange}
              onNodeClick={onNodeClick}
              fitView fitViewOptions={{ padding: 0.15 }}
              minZoom={0.08} maxZoom={2}
            >
              <Background gap={24} color="#e9eef7" />
              <Controls />
              <MiniMap nodeColor="#3b82f6" maskColor="rgba(233,238,247,0.6)" />
            </ReactFlow>
          )}
        </div>
      </div>

      {/* Detail panel */}
      <div className="w-64 bg-white border border-forge-200 rounded-lg flex flex-col shrink-0 overflow-hidden text-sm">
        <div className="bg-forge-700 text-white px-3 py-2.5 font-medium">
          {selected
            ? <span className="font-mono text-sm">{selected.id}</span>
            : <span className="text-forge-200 text-xs">Click a table to inspect</span>}
        </div>

        {selected ? (
          <div className="overflow-y-auto flex-1 p-3 space-y-3">
            {selected.actual_name && selected.actual_name !== selected.id && (
              <div>
                <div className="text-[10px] uppercase text-gray-400 mb-0.5 tracking-wide">Actual DB name</div>
                <div className="font-mono text-xs bg-gray-50 px-2 py-1 rounded border border-gray-100 break-all">{selected.actual_name}</div>
              </div>
            )}
            {(selected.primary_key || []).length > 0 && (
              <div>
                <div className="text-[10px] uppercase text-gray-400 mb-1 tracking-wide">Primary Keys</div>
                {selected.primary_key.map((c) => (
                  <div key={c} className="flex items-center gap-1.5 font-mono text-xs text-amber-800 bg-amber-50 px-2 py-0.5 rounded mb-0.5">
                    <i className="bi bi-key-fill" style={{ color: "#b45309", fontSize: 11 }} /> {c}
                  </div>
                ))}
              </div>
            )}
            <div>
              <div className="text-[10px] uppercase text-gray-400 mb-1 tracking-wide">
                All Columns ({(selected.columns || []).length})
              </div>
              <div className="max-h-72 overflow-y-auto space-y-0.5">
                {(selected.columns || []).map((c) => {
                  const isPK = (selected.primary_key || []).includes(c);
                  const dt = "";
                  const meta = colMeta(c, dt, isPK, false);
                  return (
                    <div key={c} className="flex items-center gap-1.5 font-mono text-xs px-2 py-0.5 rounded"
                      style={{ background: meta.bg }}>
                      <i className={`bi ${meta.icon}`} style={{ color: meta.color, fontSize: 11, flexShrink: 0 }} title={meta.title} />
                      <span style={{ color: "#1f2937", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{c}</span>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        ) : (
          <div className="p-3 text-xs text-gray-400 leading-relaxed space-y-2">
            <p>Click any table node to inspect its columns.</p>
            <div className="space-y-1 mt-2">
              {Object.entries(TYPE_META).map(([key, m]) => (
                <div key={key} className="flex items-center gap-2">
                  <i className={`bi ${m.icon}`} style={{ color: m.color, fontSize: 12, width: 14 }} />
                  <span style={{ color: m.color }}>{m.title}</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
