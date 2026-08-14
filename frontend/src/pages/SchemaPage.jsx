import { useEffect, useState } from "react";
import { api } from "../api/client";
import { Loader2, RefreshCw } from "lucide-react";

export default function SchemaPage() {
  const [schema, setSchema] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");

  function load(forceRefresh = false) {
    setLoading(true);
    setError(null);
    api.getFullERD(forceRefresh)
      .then((erd) => {
        const tables = {};
        erd.nodes.forEach((n) => {
          tables[n.id] = {
            actual_name: n.actual_name || n.id,
            primary_key: n.primary_key || [],
            columns: (n.columns || []).map((c) => ({ name: c, data_type: "", nullable: true })),
          };
        });
        setSchema({ erp: "D365 F&O", table_count: erd.nodes.length, tables });
      })
      .catch((e) => setError(e?.response?.data?.detail || e.message))
      .finally(() => setLoading(false));
  }

  useEffect(() => { load(false); }, []);

  const filtered = schema
    ? Object.entries(schema.tables).filter(([name]) =>
        !search.trim() || name.toLowerCase().includes(search.toLowerCase())
      )
    : [];

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div>
          <h1 className="text-2xl font-semibold">Source schema</h1>
          {schema && (
            <div className="text-sm text-gray-500 mt-0.5">
              {schema.erp} · {filtered.length === schema.table_count
                ? `${schema.table_count} tables`
                : `${filtered.length} of ${schema.table_count} tables`}
            </div>
          )}
        </div>
        <div className="flex items-center gap-2">
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter tables…"
            className="border border-forge-200 rounded-md px-3 py-1 text-sm w-48 focus:outline-none focus:ring-1 focus:ring-forge-400"
          />
          <button
            onClick={() => load(true)}
            disabled={loading}
            className="flex items-center gap-1.5 px-3 py-1.5 text-sm border border-forge-300 rounded text-forge-700 hover:bg-forge-50 disabled:opacity-50"
            title="Re-scan database"
          >
            {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
            Refresh
          </button>
        </div>
      </div>

      {loading && (
        <div className="flex items-center gap-2 text-gray-400 text-sm py-8">
          <Loader2 className="w-4 h-4 animate-spin" /> Scanning database tables…
        </div>
      )}
      {error && (
        <div className="text-sm text-amber-700 bg-amber-50 border border-amber-200 rounded px-3 py-2">
          {error}
        </div>
      )}

      {schema && (
        <div className="space-y-2">
          {filtered.length === 0 && search && (
            <div className="text-sm text-gray-400 py-4">No tables match "{search}"</div>
          )}
          {filtered.map(([name, t]) => (
            <details key={name} className="bg-white border border-forge-200 rounded-lg">
              <summary className="cursor-pointer px-4 py-3 flex items-center justify-between hover:bg-forge-50 select-none">
                <div className="flex items-center gap-3">
                  <span className="font-mono font-semibold text-forge-800">{name}</span>
                  {t.actual_name && t.actual_name !== name && (
                    <span className="text-xs text-gray-400 font-mono">{t.actual_name}</span>
                  )}
                  <span className="text-xs text-gray-400">{t.columns.length} cols</span>
                </div>
                {t.primary_key?.length > 0 && (
                  <span className="text-xs text-amber-600 font-mono">🔑 {t.primary_key.join(", ")}</span>
                )}
              </summary>
              <div className="border-t border-forge-100 px-4 py-2">
                <div className="flex flex-wrap gap-1">
                  {t.columns.map((c) => {
                    const isPK = (t.primary_key || []).includes(c.name);
                    return (
                      <span key={c.name}
                        className={`inline-block font-mono text-xs px-1.5 py-0.5 rounded ${
                          isPK ? "bg-amber-100 text-amber-800 border border-amber-200" : "bg-gray-100 text-gray-700"
                        }`}>
                        {isPK ? "🔑 " : ""}{c.name}
                      </span>
                    );
                  })}
                </div>
              </div>
            </details>
          ))}
        </div>
      )}
    </div>
  );
}
