export default function AboutPage() {
  const modules = [
    { name: "Schema Discovery", agent: "Agent 1", desc: "Connects to the live D365 F&O SQL Server, reads INFORMATION_SCHEMA, and applies keyword-based module filtering with prefix/suffix fuzzy matching to resolve actual table names." },
    { name: "Structure Reasoning", agent: "Agent 2", desc: "Builds a NetworkX directed graph from FK relationships sourced from D365 ERD documentation. Computes BFS join paths between tables and derives the ERD JSON for the dashboard." },
    { name: "RAG Enrichment", agent: "Agent 3", desc: "One LLM call per table — batches all columns together and returns business meanings and SLT/SAP field mappings. Sources: authoritative SLT targets registry, consultant documents, JSON cache." },
    { name: "SQL Generation", agent: "Agent 4", desc: "Sends the enriched schema, verified join paths, SLT target definitions, and user requirement to the configured LLM (Ollama by default). Produces a replication view, loader procedure, and field mapping registry JSON." },
    { name: "SQL Validation", agent: "Agent 5", desc: "Runs sqlfluff lint, SET NOEXEC ON parse against the live DB, and type-safety concatenation checks. Captures execution plan metrics via pyodbc message handler." },
    { name: "SAP Mapping", agent: "Agent 6", desc: "Verifies CF_E_* column coverage against the expected schema, cross-validates the field mapping registry against the generated SQL, and emits a GL coupling warning when AP/AR views are missing." },
  ];

  return (
    <div className="max-w-3xl space-y-8">
      <div>
        <h1 className="text-2xl font-semibold">About ERPForge</h1>
        <p className="text-sm text-gray-500 mt-1">
          M.Tech AI &amp; ML Dissertation · BITS Pilani WILP · insightsoftware, Hyderabad
        </p>
      </div>

      <section className="text-sm text-gray-700 leading-relaxed space-y-3">
        <p>
          ERPForge automates the generation of T-SQL extraction objects required when
          migrating financial data from <strong>Microsoft Dynamics 365 Finance &amp; Operations</strong> into
          <strong> SAP Central Finance (CFIN)</strong>. A process that previously took consultants
          2–4 weeks per engagement is reduced to approximately 20 minutes of automated
          generation followed by consultant review.
        </p>
        <p>
          The pipeline targets SAP's SLT staging interface —
          the <span className="font-mono text-xs">/1LT/CF_E_*</span> table family —
          which downstream SAP BODS / SLT ETL jobs load into ACDOCA.
          ERPForge deliberately stops at the staging interface so consultants
          can review and adjust output before any data crosses into the SAP landscape.
        </p>
      </section>

      <section>
        <h2 className="text-base font-semibold mb-3">Six-agent pipeline</h2>
        <div className="space-y-2">
          {modules.map((m) => (
            <div key={m.agent} className="bg-white border border-forge-200 rounded-lg px-4 py-3">
              <div className="flex items-center gap-2 mb-1">
                <span className="text-xs font-mono bg-forge-100 text-forge-700 px-1.5 py-0.5 rounded">{m.agent}</span>
                <span className="font-medium text-sm">{m.name}</span>
              </div>
              <p className="text-xs text-gray-500 leading-relaxed">{m.desc}</p>
            </div>
          ))}
        </div>
      </section>

      <section>
        <h2 className="text-base font-semibold mb-3">Tech stack</h2>
        <div className="flex flex-wrap gap-1.5 text-xs">
          {[
            "Python 3.11", "FastAPI", "React", "Vite", "Tailwind CSS",
            "Ollama (qwen2.5-coder)", "LangChain", "Pydantic", "NetworkX",
            "pyodbc", "SQL Server", "sqlfluff", "sqlparse", "Docker",
            "SAP CFIN / SLT / ACDOCA",
          ].map((t) => (
            <span key={t} className="bg-forge-50 border border-forge-200 text-forge-700 px-2 py-0.5 rounded font-mono">
              {t}
            </span>
          ))}
        </div>
      </section>

      <section>
        <h2 className="text-base font-semibold mb-3">SAP CFIN target tables</h2>
        <div className="flex flex-wrap gap-1.5 text-xs font-mono">
          {[
            "CF_E_HEADER", "CF_E_ACCT", "CF_E_DEBIT", "CF_E_CREDIT",
            "CF_E_PRDTAX", "CF_E_WHTAX", "CF_E_COPA", "CF_E_CLRITM",
            "CF_E_CLRWHT", "CF_E_DOCCHG", "CF_E_EXTCHG", "CF_E_EXTENT", "CF_E_EXT_IT",
          ].map((t) => (
            <span key={t} className="bg-green-50 border border-green-200 text-green-700 px-2 py-0.5 rounded">
              /1LT/{t}
            </span>
          ))}
        </div>
      </section>

      <section className="text-xs text-gray-400 border-t border-forge-100 pt-4">
        <p>Student: Bonu Raviteja · BITS ID: 2024AA05407 · Supervisor: Srinivas Javvadi</p>
        <p className="mt-0.5">Organisation: insightsoftware International Pvt Ltd, Hyderabad</p>
      </section>
    </div>
  );
}
