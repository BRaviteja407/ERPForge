import { useEffect, useState } from "react";
import { api } from "../api/client";
import { CheckCircle2, AlertCircle, Loader2 } from "lucide-react";

export default function SettingsPage() {
  const [settings, setSettings] = useState(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    api.getSettings().then(setSettings).catch(() => {});
  }, []);

  function handleChange(field, value) {
    setSettings((s) => ({ ...s, [field]: value }));
    setSaved(false);
  }

  function handleSave() {
    setSaving(true);
    setError(null);
    api.saveSettings(settings)
      .then(() => { setSaved(true); setSaving(false); })
      .catch((e) => { setError(e?.response?.data?.detail || e.message); setSaving(false); });
  }

  if (!settings) return (
    <div className="flex items-center gap-2 text-gray-400 mt-8">
      <Loader2 className="w-4 h-4 animate-spin" /> Loading settings…
    </div>
  );

  return (
    <div className="max-w-xl space-y-8">
      <div>
        <h1 className="text-2xl font-semibold">Settings</h1>
        <p className="text-sm text-gray-500 mt-1">
          Configure your D365 environment. Changes take effect on the next generation run.
        </p>
      </div>

      {/* Table name prefix / suffix */}
      <section className="bg-white border border-forge-200 rounded-lg p-5 space-y-4">
        <div>
          <h2 className="font-semibold text-gray-800">Table name format</h2>
          <p className="text-xs text-gray-500 mt-1">
            Cloud-hosted D365 environments often add prefixes or suffixes to table names.
            For example <span className="font-mono">ISW_VendTrans_Staging</span> has
            prefix <span className="font-mono">ISW</span>, separator <span className="font-mono">_</span>,
            and suffix <span className="font-mono">Staging</span>.
            Leave blank if your DB uses plain D365 names like <span className="font-mono">VendTrans</span>.
          </p>
        </div>

        <div className="grid grid-cols-3 gap-3">
          <div>
            <label className="text-xs font-medium text-gray-600 block mb-1">Prefix</label>
            <input
              value={settings.table_prefix || ""}
              onChange={(e) => handleChange("table_prefix", e.target.value)}
              placeholder="e.g. ISW"
              className="w-full border border-forge-200 rounded px-2 py-1.5 text-sm font-mono focus:outline-none focus:ring-1 focus:ring-forge-400"
            />
          </div>
          <div>
            <label className="text-xs font-medium text-gray-600 block mb-1">Separator</label>
            <input
              value={settings.table_separator ?? "_"}
              onChange={(e) => handleChange("table_separator", e.target.value)}
              placeholder="_"
              className="w-full border border-forge-200 rounded px-2 py-1.5 text-sm font-mono focus:outline-none focus:ring-1 focus:ring-forge-400"
            />
          </div>
          <div>
            <label className="text-xs font-medium text-gray-600 block mb-1">Suffix</label>
            <input
              value={settings.table_suffix || ""}
              onChange={(e) => handleChange("table_suffix", e.target.value)}
              placeholder="e.g. Staging"
              className="w-full border border-forge-200 rounded px-2 py-1.5 text-sm font-mono focus:outline-none focus:ring-1 focus:ring-forge-400"
            />
          </div>
        </div>

        <div className="bg-forge-50 rounded px-3 py-2 text-xs text-forge-700 font-mono">
          Result: {settings.table_prefix || ""}{settings.table_separator ?? "_"}VendTrans{settings.table_separator ?? "_"}{settings.table_suffix || ""}
          {(!settings.table_prefix && !settings.table_suffix) && " (plain D365 name — no transformation)"}
        </div>
      </section>

      {/* LLM model */}
      <section className="bg-white border border-forge-200 rounded-lg p-5 space-y-3">
        <h2 className="font-semibold text-gray-800">LLM model</h2>
        <div className="space-y-1">
          {[
            { value: "qwen2.5-coder:3b", label: "Ollama · qwen2.5-coder:3b", note: "Default — local, no API key, unlimited (fits ~4 GB RAM)" },
            { value: "qwen2.5-coder:7b", label: "Ollama · qwen2.5-coder:7b", note: "Better quality — needs ~8 GB RAM" },
            { value: "qwen2.5-coder:32b", label: "Ollama · qwen2.5-coder:32b", note: "Best local quality — needs ~24 GB RAM" },
          ].map((m) => (
            <label key={m.value} className="flex items-center gap-3 cursor-pointer p-2 rounded hover:bg-forge-50">
              <input
                type="radio"
                name="llm_model"
                value={m.value}
                checked={settings.llm_model === m.value}
                onChange={() => handleChange("llm_model", m.value)}
                className="accent-forge-600"
              />
              <span className="text-sm font-medium">{m.label}</span>
              <span className="text-xs text-gray-400">{m.note}</span>
            </label>
          ))}
        </div>
      </section>

      {/* Save */}
      <div className="flex items-center gap-3">
        <button
          onClick={handleSave}
          disabled={saving}
          className="px-4 py-2 bg-forge-600 text-white text-sm font-medium rounded hover:bg-forge-700 disabled:opacity-50 flex items-center gap-2"
        >
          {saving && <Loader2 className="w-4 h-4 animate-spin" />}
          Save settings
        </button>
        {saved && (
          <span className="flex items-center gap-1 text-green-700 text-sm">
            <CheckCircle2 className="w-4 h-4" /> Saved — restart backend to apply
          </span>
        )}
        {error && (
          <span className="flex items-center gap-1 text-red-600 text-sm">
            <AlertCircle className="w-4 h-4" /> {error}
          </span>
        )}
      </div>
    </div>
  );
}
