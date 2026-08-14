import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Info, Loader2, Lock, Sparkles } from "lucide-react";
import { api, describeError, readableMessage } from "../api/client";
import { ErrorState } from "../components/Common/States";
import StepTracker, { TOTAL_STEPS, stepLabel } from "../components/Common/PipelineSteps";
import LiveLog from "../components/Common/LiveLog";
import {
  StatusCard, useHealth, dbState, llmState, llmDetailText, llmModelName,
} from "../components/Common/HealthStatus";

const MODULES = [
  {
    id: "AP", label: "Accounts Payable",
    desc: "Vendor invoices, payments, expense lines, withholding tax.",
    lines: ["Purchase Invoices", "Vendor Payments", "Credit Notes", "WHT Lines"],
    predefined: `Generate a production-quality AP replication view named OT_D365FNO_AP_VIEW for SAP Central Finance migration.

The view must cover ALL of the following business scenarios using UNION ALL:

1. PURCHASE INVOICES — EXPENSE LINES (LINE_TYPE = 'LINE')
   Filter: GeneralJournalEntry joined to GeneralJournalAccountEntry where POSTINGTYPE = 4 (vendor expense)
   Include: vendor account, invoice amount in transaction and accounting currency, cost centre, profit centre, natural account

2. PURCHASE INVOICES — VENDOR LIABILITY LINES (LINE_TYPE = 'CREDIT')
   Filter: POSTINGTYPE = 74 (vendor balance)
   Include: vendor identifier = UPPER(RIGHT(CAST(INVOICEACCOUNT AS NVARCHAR(20)),6) + '_' + UPPER(DATAAREAID))

3. VENDOR PAYMENTS (LINE_TYPE = 'CREDIT')
   Source: VendTrans where TRANSTYPE = 4 (payment)
   Include: payment voucher, cleared date, clearing document reference

4. CREDIT NOTES / ADJUSTMENTS (LINE_TYPE = 'LINE')
   Source: VendTrans where TRANSTYPE = 6 (credit note)

5. PRODUCT TAX LINES (LINE_TYPE = 'PRDTAX')
   Source: GeneralJournalAccountEntry where POSTINGTYPE = 41 (tax)
   Include: TAX_CODE from the transaction, taxable base amount doc and local currency

6. WITHHOLDING TAX LINES (LINE_TYPE = 'WHTAX')
   Source: GeneralJournalAccountEntry where POSTINGTYPE = 75 (WHT)
   Include: WHT_CODE, WHT base and amount in document and local currency

Column requirements for ALL branches:
- JE_HEADER_ID = CAST(GE.RECID AS NVARCHAR(20)) + ':' + UPPER(GE.SUBLEDGERVOUCHERDATAAREAID)
- JE_LINE_NUM = CAST(GAE.RECID AS NVARCHAR(20))
- COMPANY_CODE = UPPER(GE.SUBLEDGERVOUCHERDATAAREAID)
- POSTED_DATE = GE.ACCOUNTINGDATE
- FISCAL_YEAR = YEAR(GE.ACCOUNTINGDATE)
- FISCAL_PERIOD = MONTH(GE.ACCOUNTINGDATE)
- DOCUMENT_CURRENCY_CODE from transaction currency
- AMT_DOCUMENT_CURR — amount in transaction currency (positive for debits, negative for credits)
- AMT_COMP_CODE_CURR — accounting currency equivalent
- NATURAL_ACCOUNT from MainAccount.MAINACCOUNTID via DimensionAttributeValueCombination
- LINE_TYPE literal per branch
- FI_MODULE = 'AP'
- USERNAME = GE.CREATEDBY or equivalent
- All numeric+string concatenations must use explicit CAST(expr AS NVARCHAR)
- Every column must have an inline comment: -- D365.source -> /1LT/CF_E_TABLE.FIELD -> SAP.TARGET
- End with GO`,
  },
  {
    id: "AR", label: "Accounts Receivable",
    desc: "Customer invoices, settlements, dunning transactions.",
    lines: ["Sales Invoices", "Customer Payments", "Credit Memos"],
    predefined: `Generate a production-quality AR replication view named OT_D365FNO_AR_VIEW for SAP Central Finance migration.

The view must cover ALL of the following business scenarios using UNION ALL:

1. SALES INVOICES — REVENUE LINES (LINE_TYPE = 'LINE')
   Filter: GeneralJournalAccountEntry where POSTINGTYPE = 3 (customer revenue)
   Include: revenue account, invoice amount in transaction and accounting currency

2. SALES INVOICES — CUSTOMER RECEIVABLE LINES (LINE_TYPE = 'DEBIT')
   Filter: POSTINGTYPE = 73 (customer balance)
   Include: customer identifier = UPPER(RIGHT(CAST(INVOICEACCOUNT AS NVARCHAR(20)),6) + '_' + UPPER(DATAAREAID))
   Include: due date, payment terms, baseline date

3. CUSTOMER PAYMENTS / RECEIPTS (LINE_TYPE = 'DEBIT')
   Source: CustTrans where TRANSTYPE = 4 (payment)
   Include: clearing date, clearing document reference, settlement voucher

4. CREDIT MEMOS (LINE_TYPE = 'LINE')
   Source: CustTrans where TRANSTYPE = 6 (credit note / return)
   Include: original invoice reference

5. PRODUCT TAX LINES (LINE_TYPE = 'PRDTAX')
   Source: GeneralJournalAccountEntry where POSTINGTYPE = 41
   Include: tax code, taxable base in transaction and accounting currency

Column requirements for ALL branches:
- JE_HEADER_ID = CAST(GE.RECID AS NVARCHAR(20)) + ':' + UPPER(GE.SUBLEDGERVOUCHERDATAAREAID)
- JE_LINE_NUM = CAST(GAE.RECID AS NVARCHAR(20))
- COMPANY_CODE = UPPER(GE.SUBLEDGERVOUCHERDATAAREAID)
- POSTED_DATE = GE.ACCOUNTINGDATE
- FISCAL_YEAR = YEAR(GE.ACCOUNTINGDATE)
- FISCAL_PERIOD = MONTH(GE.ACCOUNTINGDATE)
- DOCUMENT_CURRENCY_CODE from transaction currency
- AMT_DOCUMENT_CURR — amount in transaction currency
- AMT_COMP_CODE_CURR — accounting currency equivalent
- NATURAL_ACCOUNT from MainAccount.MAINACCOUNTID via DimensionAttributeValueCombination
- COST_CENTER and PROFIT_CENTER from dimension values where available
- LINE_TYPE literal per branch
- FI_MODULE = 'AR'
- All numeric+string concatenations must use explicit CAST(expr AS NVARCHAR)
- Every column must have an inline comment: -- D365.source -> /1LT/CF_E_TABLE.FIELD -> SAP.TARGET
- End with GO`,
  },
  {
    id: "GL", label: "General Ledger",
    desc: "Journal entries, CO-PA characteristics, document changes.",
    lines: ["Journal Entries", "CO-PA Lines", "Doc Changes"],
    predefined: `Generate a production-quality GL replication view named OT_D365FNO_GL_VIEW for SAP Central Finance migration.

The view must cover ALL of the following business scenarios using UNION ALL:

1. GENERAL JOURNAL ENTRIES — DEBIT LINES (LINE_TYPE = 'LINE')
   Source: GeneralJournalEntry joined to GeneralJournalAccountEntry
   Filter: ISCREDIT = 0 (debit entries)
   Exclude vouchers already captured in AP (use NOT EXISTS against OT_D365FNO_AP_VIEW)
   Exclude vouchers already captured in AR (use NOT EXISTS against OT_D365FNO_AR_VIEW)

2. GENERAL JOURNAL ENTRIES — CREDIT LINES (LINE_TYPE = 'LINE')
   Filter: ISCREDIT = 1 (credit entries)
   Same NOT EXISTS exclusion as above

3. CO-PA CHARACTERISTIC LINES (LINE_TYPE = 'COPA')
   Source: GeneralJournalAccountEntry where POSTINGTYPE relates to profitability segments
   Include: FIELDNAME = dimension attribute name, VALUE = dimension attribute value
   These represent controlling data for CO-PA replication

4. ACCRUALS AND ADJUSTMENTS (LINE_TYPE = 'LINE')
   Source: GeneralJournalEntry where JOURNALNUMBER is not null
   Filter: manual journal entries (not sub-ledger driven)

Column requirements for ALL branches:
- JE_HEADER_ID = CAST(GE.RECID AS NVARCHAR(20)) + ':' + UPPER(GE.SUBLEDGERVOUCHERDATAAREAID)
- JE_LINE_NUM = CAST(GAE.RECID AS NVARCHAR(20))
- JE_CATEGORY = GE.POSTINGLAYER or document type indicator
- COMPANY_CODE = UPPER(GE.SUBLEDGERVOUCHERDATAAREAID)
- POSTED_DATE = GE.ACCOUNTINGDATE
- FISCAL_YEAR = YEAR(GE.ACCOUNTINGDATE)
- FISCAL_PERIOD = MONTH(GE.ACCOUNTINGDATE)
- DOCUMENT_CURRENCY_CODE = GAE.TRANSACTIONCURRENCYCODE
- AMT_DOCUMENT_CURR = GAE.TRANSACTIONCURRENCYAMOUNT
- AMT_COMP_CODE_CURR = GAE.ACCOUNTINGCURRENCYAMOUNT
- NATURAL_ACCOUNT = MA.MAINACCOUNTID via DimensionAttributeValueCombination join on LEDGERACCOUNT
- COST_CENTER and PROFIT_CENTER from dimension split values where available
- LEDGER_TYPE = GE.POSTINGLAYER
- LINE_TYPE literal per branch
- FI_MODULE = 'GL'
- All numeric+string concatenations must use explicit CAST(expr AS NVARCHAR)
- Every column must have an inline comment: -- D365.source -> /1LT/CF_E_TABLE.FIELD -> SAP.TARGET
- End with GO`,
  },
];

const TERMINAL = ["success", "partial", "failure", "cancelled"];

function isTerminal(status) {
  return TERMINAL.includes(status);
}

const RUN_STATUS_STYLE = {
  success: "bg-green-100 text-green-800 border-green-200",
  failure: "bg-red-100 text-red-800 border-red-200",
  partial: "bg-amber-100 text-amber-800 border-amber-200",
  running: "bg-blue-100 text-blue-800 border-blue-200",
  pending: "bg-gray-100 text-gray-600 border-gray-200",
  cancelled: "bg-gray-100 text-gray-600 border-gray-200",
};

function formatElapsed(seconds) {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return "—";
  const s = Math.floor(seconds);
  const m = Math.floor(s / 60);
  const rem = s % 60;
  if (m === 0) return `${rem}s`;
  const h = Math.floor(m / 60);
  if (h > 0) return `${h}h ${m % 60}m ${rem}s`;
  return `${m}m ${rem}s`;
}

// Counters are new backend fields — older run records simply will not have
// them, so render an em dash rather than "undefined" or "NaN".
function formatCount(value) {
  return Number.isFinite(value) ? value.toLocaleString() : "—";
}

function Counter({ label, display, hint, tone = "plain" }) {
  const toneClass =
    tone === "warn" ? "text-amber-700" :
    tone === "accent" ? "text-forge-700" :
    "text-gray-800";
  return (
    <div className="bg-white border border-forge-200 rounded-lg px-3 py-2.5">
      <div className="text-[10px] uppercase tracking-wide text-gray-500">{label}</div>
      <div className={`text-xl font-semibold tabular-nums ${toneClass}`}>{display}</div>
      {hint && <div className="text-[10px] text-gray-400 mt-0.5 leading-snug">{hint}</div>}
    </div>
  );
}

export default function GeneratePage() {
  const navigate = useNavigate();

  // ── Request form state ───────────────────────────────────────────────
  const [selected, setSelected] = useState("AP");
  const [refresh, setRefresh] = useState(false);
  const [reqMode, setReqMode] = useState("predefined");   // "predefined" | "custom"
  const [customReq, setCustomReq] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);

  // ── Live run state ───────────────────────────────────────────────────
  const [runId, setRunId] = useState(null);
  const [run, setRun] = useState(null);
  const [runError, setRunError] = useState(null);
  const [cancelling, setCancelling] = useState(false);
  const [, setTick] = useState(0);
  const lastActivityRef = useRef(Date.now());

  // ── Backend health (DB + Ollama) ─────────────────────────────────────
  const { health, checking, error: healthError } = useHealth(20000);
  const db = dbState(health, checking);
  const llm = llmState(health, checking);

  // ── Canonical predefined prompts ─────────────────────────────────────
  // The backend owns the predefined requirement text (prompts/templates.py),
  // because the view name is parsed back out of that text. The local MODULES
  // copy is only a fallback for when the backend is unreachable.
  const [serverPrompts, setServerPrompts] = useState(null);
  useEffect(() => {
    let stopped = false;
    api.getPrompts()
      .then((data) => { if (!stopped) setServerPrompts(data); })
      .catch(() => { /* fall back to the bundled text */ });
    return () => { stopped = true; };
  }, []);

  const activeMod = MODULES.find((m) => m.id === selected) || MODULES[0];
  const serverMod = (serverPrompts?.modules || []).find((m) => m.module === selected);
  const predefinedText = serverMod?.requirement || activeMod.predefined;
  const effectiveReq = reqMode === "predefined" ? predefinedText : customReq;

  const status = run?.status || (runId ? "pending" : null);
  const inFlight = status === "running" || status === "pending";
  const finished = isTerminal(status);

  // Poll the run record while it is in flight.
  useEffect(() => {
    if (!runId) return undefined;
    let stopped = false;
    let timer = null;
    const load = () => {
      api.getRun(runId)
        .then((r) => {
          if (stopped) return;
          setRun(r);
          setRunError(null);
          if (isTerminal(r?.status) && timer) {
            clearInterval(timer);
            timer = null;
          }
        })
        .catch((e) => {
          if (!stopped) setRunError(describeError(e, "Lost contact with the running pipeline."));
        });
    };
    load();
    timer = setInterval(load, 2000);
    return () => { stopped = true; if (timer) clearInterval(timer); };
  }, [runId]);

  // 1-second clock so the elapsed and heartbeat read-outs keep moving.
  useEffect(() => {
    if (!inFlight) return undefined;
    const id = setInterval(() => setTick((t) => t + 1), 1000);
    return () => clearInterval(id);
  }, [inFlight]);

  // Any change to a progress signal counts as activity — this is what lets the
  // operator tell "working" from "hung" during the long enrichment stage.
  const progressSignature = [
    (run?.steps_completed || []).length,
    run?.current_step || "",
    run?.llm_calls ?? 0,
    run?.search_calls ?? 0,
  ].join("|");

  useEffect(() => { lastActivityRef.current = Date.now(); }, [progressSignature]);

  const startedMs = run?.started_at ? new Date(run.started_at).getTime() : NaN;
  const elapsed = Number.isFinite(startedMs)
    ? (finished && Number.isFinite(run?.duration_seconds)
        ? run.duration_seconds
        : (Date.now() - startedMs) / 1000)
    : null;
  const idleSeconds = Math.max(0, Math.floor((Date.now() - lastActivityRef.current) / 1000));

  async function onSubmit() {
    setSubmitting(true);
    setError(null);
    setRun(null);
    setRunError(null);
    try {
      const result = await api.generate(selected, refresh, effectiveReq);
      if (!result?.run_id) {
        throw new Error("The backend accepted the request but did not return a run id.");
      }
      lastActivityRef.current = Date.now();
      setRun({
        run_id: result.run_id,
        module: result.module || selected,
        status: result.status || "pending",
        started_at: result.started_at || new Date().toISOString(),
        steps_completed: [],
      });
      setRunId(result.run_id);
    } catch (e) {
      setError(describeError(e, "Could not start the generation run."));
    } finally {
      setSubmitting(false);
    }
  }

  function handleCancel() {
    if (!runId) return;
    setCancelling(true);
    api.cancelRun(runId)
      .then(() => api.getRun(runId))
      .then((r) => setRun(r))
      .catch((e) => setRunError(describeError(e, "Could not cancel this run.")))
      .finally(() => setCancelling(false));
  }

  function resetForm() {
    setRunId(null);
    setRun(null);
    setRunError(null);
    setError(null);
  }

  const generateBlocked = db === "bad" || llm === "bad";

  // ── Live run view ────────────────────────────────────────────────────
  if (runId) {
    const stepsDone = (run?.steps_completed || []).length;
    return (
      <div className="max-w-3xl space-y-5">
        <div>
          <div className="flex items-center gap-3 flex-wrap">
            <h1 className="text-2xl font-semibold">
              {inFlight ? "Generating…" : "Generation finished"}
            </h1>
            <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border text-xs font-medium ${RUN_STATUS_STYLE[status] || RUN_STATUS_STYLE.pending}`}>
              {inFlight && <Loader2 className="w-3 h-3 animate-spin" />}
              {status || "pending"}
            </span>
          </div>
          <div className="text-sm text-gray-500 mt-1">
            Module <b>{run?.module || selected}</b> · run{" "}
            <span className="font-mono text-xs">{runId}</span>
            {run?.object_name && <> · <span className="font-mono text-xs">{run.object_name}</span></>}
          </div>
        </div>

        {runError && (
          <ErrorState
            message={runError}
            suggestion="The pipeline may still be running on the server. Reload the page, or open the run from the Runs list."
          />
        )}

        {/* Pipeline step indicator — the stage running right now is called out */}
        <section className="bg-white border border-forge-200 rounded-lg p-4">
          <h2 className="text-sm font-semibold text-gray-700 mb-3">Pipeline progress</h2>
          <StepTracker
            layout="rows"
            completed={run?.steps_completed || []}
            currentStep={run?.current_step || null}
            status={status || "pending"}
          />
        </section>

        {/* Live activity counters — proof the run is moving, not hung */}
        <section className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          <Counter
            label="LLM calls"
            display={formatCount(run?.llm_calls)}
            hint="Ollama requests so far"
            tone="accent"
          />
          <Counter
            label="Web searches"
            display={formatCount(run?.search_calls)}
            hint="Retrieval lookups so far"
          />
          <Counter
            label="Elapsed"
            display={formatElapsed(elapsed)}
            hint={inFlight ? "since the run started" : "total runtime"}
          />
          <Counter
            label={inFlight ? "Since last update" : "Stages done"}
            display={inFlight ? `${idleSeconds}s` : `${stepsDone}/${TOTAL_STEPS}`}
            hint={inFlight ? "progress heartbeat" : "of 8 pipeline stages"}
            tone={inFlight && idleSeconds > 120 ? "warn" : "plain"}
          />
        </section>

        {inFlight && idleSeconds > 180 && (
          <ErrorState
            tone="warning"
            message={`No new pipeline activity for ${idleSeconds} seconds.`}
            suggestion="RAG enrichment makes one LLM call per table and is slow on a local model — check the log below before assuming the run is stuck."
          />
        )}

        {/* Live SSE log, with the active stage named alongside it */}
        <section>
          <div className="flex items-center justify-between mb-2 gap-3 flex-wrap">
            <h2 className="text-sm font-semibold text-gray-700">Live pipeline log</h2>
            <span className="text-xs text-gray-500">
              {run?.current_step
                ? <>Active stage: <b className="text-forge-700">{stepLabel(run.current_step)}</b></>
                : inFlight ? "Waiting for the next stage…" : "Run complete"}
            </span>
          </div>
          <LiveLog runId={runId} running={inFlight} maxHeight="max-h-80" />
        </section>

        {run?.error && run?.status !== "cancelled" && (
          <ErrorState
            message={readableMessage(run.error, "The pipeline reported an error.")}
            suggestion="Open the full run detail for the validation report and any artefacts that were produced."
          />
        )}

        {/* Actions */}
        <div className="flex items-center gap-3 flex-wrap">
          {inFlight && (
            <button
              onClick={handleCancel}
              disabled={cancelling}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm rounded-md border border-red-300 text-red-700 bg-red-50 hover:bg-red-100 disabled:opacity-50 transition"
            >
              {cancelling ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <span>■</span>}
              Stop run
            </button>
          )}
          <button
            onClick={() => navigate(`/runs/${runId}`)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm rounded-md bg-forge-600 text-white hover:bg-forge-700 transition"
          >
            Open full run detail
          </button>
          {finished && (
            <button
              onClick={resetForm}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm rounded-md border border-forge-200 text-forge-700 bg-white hover:bg-forge-50 transition"
            >
              Configure another run
            </button>
          )}
        </div>
      </div>
    );
  }

  // ── Request form view ────────────────────────────────────────────────
  return (
    <div className="max-w-3xl">
      <h1 className="text-2xl font-semibold mb-1">Generate extraction objects</h1>
      <p className="text-sm text-gray-500 mb-5">
        Select a financial module, choose predefined or custom requirements, then click Generate.
        ERPForge introspects the live D365 schema, enriches every column via the RAG pipeline,
        and generates a replication view + loader procedure aligned to{" "}
        <span className="font-mono text-xs">/1LT/CF_E_*</span>.
      </p>

      {/* Connection status — database and Ollama, same green/red dot pattern */}
      <div className="grid sm:grid-cols-2 gap-3 mb-2">
        <StatusCard
          state={db}
          checking={checking && !health}
          checkingLabel="Checking D365 connection…"
          title={db === "ok" ? "D365 database connected" : "D365 database not connected"}
          detail={
            db === "ok"
              ? (health?.db_detail || "Ready to introspect the live schema.")
              : (health?.db_detail
                  || healthError
                  || "Check DB_SERVER, DB_DATABASE and credentials in backend/.env. ODBC Driver 18 must be installed.")
          }
        />
        <StatusCard
          state={llm}
          checking={checking && !health}
          checkingLabel="Checking Ollama…"
          title={
            llm === "ok" ? `Ollama ready · ${llmModelName(health)}` :
            llm === "bad" ? `Ollama not ready · ${llmModelName(health)}` :
            `Ollama · ${llmModelName(health)}`
          }
          detail={llmDetailText(health, llm)}
        />
      </div>
      <div className="text-xs text-gray-400 mb-5 font-mono">
        {health?.llm_base_url ? `LLM endpoint: ${health.llm_base_url}` : " "}
      </div>

      {/* Module cards */}
      <div className="grid grid-cols-3 gap-3 mb-5">
        {MODULES.map((m) => (
          <button
            key={m.id}
            onClick={() => setSelected(m.id)}
            className={`text-left p-4 rounded-lg border transition ${
              selected === m.id
                ? "border-forge-500 bg-forge-50 ring-2 ring-forge-500/30"
                : "border-forge-200 bg-white hover:border-forge-400"
            }`}
          >
            <div className="font-mono text-sm font-bold text-forge-700">{m.id}</div>
            <div className="font-medium text-sm mt-1">{m.label}</div>
            <div className="text-xs text-gray-500 mt-1 mb-2">{m.desc}</div>
            <div className="flex flex-wrap gap-1">
              {m.lines.map((l) => (
                <span key={l} className="text-xs bg-forge-100 text-forge-600 px-1.5 py-0.5 rounded">
                  {l}
                </span>
              ))}
            </div>
          </button>
        ))}
      </div>

      {/* Requirement mode toggle */}
      <div className="mb-3 flex items-center gap-6">
        <span className="text-sm font-medium text-gray-700">Requirement</span>
        <label className="flex items-center gap-2 cursor-pointer select-none text-sm">
          <input
            type="radio"
            name="reqMode"
            value="predefined"
            checked={reqMode === "predefined"}
            onChange={() => setReqMode("predefined")}
            className="accent-forge-600"
          />
          Use predefined prompt for {selected}
        </label>
        <label className="flex items-center gap-2 cursor-pointer select-none text-sm">
          <input
            type="radio"
            name="reqMode"
            value="custom"
            checked={reqMode === "custom"}
            onChange={() => setReqMode("custom")}
            className="accent-forge-600"
          />
          Write my own
        </label>
      </div>

      {/* Predefined prompt — read-only when selected, greyed out when custom */}
      <div className={`mb-4 transition-opacity ${reqMode === "custom" ? "opacity-40 pointer-events-none" : ""}`}>
        <div className="flex items-center gap-2 mb-1">
          <span className="text-xs font-medium text-gray-500 uppercase tracking-wide">
            Predefined prompt — {activeMod.label}
          </span>
          {reqMode === "predefined" && <Lock className="w-3 h-3 text-gray-400" />}
          {serverMod?.view_name && (
            <span className="text-[10px] font-mono bg-forge-100 text-forge-700 px-1.5 py-0.5 rounded">
              creates {serverMod.view_name}
            </span>
          )}
        </div>
        <pre className="w-full bg-gray-50 border border-forge-200 rounded-md px-3 py-2.5 text-xs font-mono text-gray-700 whitespace-pre-wrap leading-relaxed max-h-52 overflow-y-auto">
          {predefinedText}
        </pre>
      </div>

      {/* Custom prompt textarea — greyed out when predefined */}
      <div className={`mb-5 transition-opacity ${reqMode === "predefined" ? "opacity-40 pointer-events-none" : ""}`}>
        <div className="flex items-center gap-2 mb-1">
          <span className="text-xs font-medium text-gray-500 uppercase tracking-wide">
            Custom requirement
          </span>
        </div>
        <textarea
          value={customReq}
          onChange={(e) => setCustomReq(e.target.value)}
          rows={5}
          disabled={reqMode === "predefined"}
          className="w-full border border-forge-200 rounded-md px-3 py-2 text-sm font-mono text-gray-800 focus:outline-none focus:ring-2 focus:ring-forge-400 resize-y disabled:bg-gray-50"
          placeholder={`Describe your specific requirements for ${selected} — e.g. filter TRANSTYPE = 3, use ISW_ table prefix, add NOT EXISTS guard for AP vouchers...`}
        />
        <div className="flex items-start gap-1.5 mt-1.5 text-xs text-gray-400">
          <Info className="w-3 h-3 mt-0.5 shrink-0" />
          <span>
            <b className="text-gray-500">Name the view explicitly</b> — e.g. “create a view named
            MY_AP_EXTRACT that …”. The name you write is parsed out of this prompt and enforced
            against the generated SQL. Beyond that, the more specific you are the better: include
            filter conditions, table prefixes, and any business logic a consultant would apply.
          </span>
        </div>
      </div>

      {/* Options row */}
      <label className="flex items-center gap-2 text-sm mb-5 select-none text-gray-700 cursor-pointer">
        <input
          type="checkbox"
          checked={refresh}
          onChange={(e) => setRefresh(e.target.checked)}
          className="w-4 h-4 accent-forge-600"
        />
        Force re-read of source schema (use when the database schema has changed)
      </label>

      {error && (
        <ErrorState
          className="mb-4"
          message={error}
          suggestion="Confirm the backend is running and the selected module is one of AP, AR or GL."
        />
      )}

      <button
        onClick={onSubmit}
        disabled={submitting || generateBlocked || (reqMode === "custom" && !customReq.trim())}
        className="inline-flex items-center gap-2 px-5 py-2.5 rounded-md bg-forge-600 text-white font-medium hover:bg-forge-700 disabled:opacity-40 disabled:cursor-not-allowed transition"
      >
        {submitting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />}
        {submitting ? "Submitting…" : "Generate"}
      </button>
      {generateBlocked && (
        <div className="text-xs text-gray-500 mt-2">
          Generation is disabled until both the database and the LLM report healthy.
          Fix the status above, then retry — the check re-runs every 20 seconds.
        </div>
      )}
    </div>
  );
}
