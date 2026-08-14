import {
  CheckingPill, StatusPill, useHealth,
  dbState, llmState, llmDetailText, llmModelName,
} from "../Common/HealthStatus";

export default function TopBar() {
  const { health, checking } = useHealth(30000);

  const db = dbState(health, checking);
  const llm = llmState(health, checking);

  return (
    <header className="h-14 bg-white border-b border-forge-200 px-6 flex items-center justify-between">
      <div className="text-sm text-gray-500">RAG-augmented database object generation</div>

      <div className="flex items-center gap-5 text-sm">

        {/* D365 connection status */}
        {checking && !health ? (
          <CheckingPill label="Connecting to D365…" />
        ) : (
          <StatusPill
            state={db}
            label={db === "ok" ? "D365 Finance & Operations — connected" : "D365 — not connected"}
            title={health?.db_detail || "Check the DB_* credentials in backend/.env"}
          />
        )}

        {/* Ollama / model status — same dot pattern as the D365 indicator */}
        {checking && !health ? (
          <CheckingPill label="Checking Ollama…" />
        ) : (
          <StatusPill
            state={llm}
            label={
              llm === "ok" ? `Ollama · ${llmModelName(health)}` :
              llm === "bad" ? `Ollama · ${llmModelName(health)} — unavailable` :
              `Ollama · ${llmModelName(health)}`
            }
            title={llmDetailText(health, llm)}
          />
        )}
      </div>
    </header>
  );
}
