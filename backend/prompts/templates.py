"""
Centralised LangChain prompt templates and prompt-derived contracts.

Three things in here are contractual rather than advisory:

  1. **The view name comes from the prompt.** There is no hardcoded per-module
     name enforced anywhere in the pipeline. Each predefined AP/AR/GL template
     states one specific view name *in its own text*; a free-form user prompt
     states whichever name the user wants. :func:`resolve_view_name` parses that
     name out of the prompt text, and the resolved string is then threaded
     through generation and validation as the single source of truth.
  2. **Unified view shape.** Every module view emits the same 52-column list
     (``data/view_column_schemas.UNIFIED_VIEW_COLUMNS``), NULL-padding the
     columns it does not source, so one shared ``source_stg`` can be loaded with
     ``SELECT *``.
  3. **Loader shape.** ``INSERT INTO source_stg SELECT * FROM <view> WHERE
     <date range> AND <document id>``, with all three parameters nullable.
     No LINE_TYPE branching — see SPEC.md Section 11.3.
"""

from __future__ import annotations

import re
from typing import Optional

from langchain_core.prompts import ChatPromptTemplate, SystemMessagePromptTemplate


# Default names written into each predefined template's text. These are the
# starting point for the predefined prompts only — they are NOT enforced as a
# constant anywhere. Whatever name ends up in the prompt text is what wins.
DEFAULT_VIEW_NAME_BY_MODULE = {
    "AP": "OT_D365FNO_AP_VIEW",
    "AR": "OT_D365FNO_AR_VIEW",
    "GL": "OT_D365FNO_GL_VIEW",
}

# Every loader lands rows here. Shared across AP/AR/GL; the originating module is
# implied by VIEW_DEFINITION, which the view populates per branch.
SOURCE_STAGING_TABLE = "source_stg"

# The view column filtered on by default when the prompt does not say otherwise.
DEFAULT_DOCUMENT_ID_COLUMN = "JE_HEADER_ID"

# The view column used for the loader's date-range filter.
DEFAULT_DATE_COLUMN = "POSTED_DATE"


# ── Prompt parsing ────────────────────────────────────────────────────────────
_IDENT = r"[A-Za-z_][A-Za-z0-9_$#@]*"

# A possibly schema-qualified object reference, e.g. dbo.MY_VIEW or [dbo].[MY_VIEW].
_QUALIFIED = rf"(?:\[?{_IDENT}\]?\s*\.\s*)*\[?{_IDENT}\]?"

# Ordered by specificity — the first pattern that matches wins.
_VIEW_NAME_PATTERNS = [
    rf"\bCREATE\s+(?:OR\s+ALTER\s+)?VIEW\s+(?P<name>{_QUALIFIED})",
    rf"\bview\s+(?:must\s+be\s+)?named\s+(?:exactly\s+)?[`'\"\[]?(?P<name>{_IDENT})",
    rf"\bnamed\s+exactly\s+[`'\"\[]?(?P<name>{_IDENT})",
    rf"\bview\s+called\s+[`'\"\[]?(?P<name>{_IDENT})",
    rf"\bview\s+name\s*[:=]\s*[`'\"\[]?(?P<name>{_IDENT})",
    rf"\bcreate\s+a\s+view\s+[`'\"\[]?(?P<name>{_IDENT})",
]

_DOC_COLUMN_PATTERNS = [
    rf"\bfilter\s+(?:on|by)\s+(?:the\s+)?[`'\"\[]?(?P<col>{_IDENT})\]?\s+column",
    rf"\bdocument\s+id\s+column\s*(?:is|=|:)\s*[`'\"\[]?(?P<col>{_IDENT})",
    rf"\bfilter\s+(?:on|by)\s+[`'\"\[]?(?P<col>{_IDENT})\]?\b",
]

# Words that look like identifiers but are never a view name.
_NAME_STOPWORDS = {
    "THE", "A", "AN", "THAT", "WHICH", "IT", "THIS", "NAMED", "EXACTLY", "CALLED",
}


def extract_view_name(prompt_text: str) -> Optional[str]:
    """
    Parse the view name a prompt asks for.

    Works identically for a predefined template's text and for a free-form user
    prompt, which is why the templates state their name explicitly. Returns None
    when the prompt does not name a view.
    """
    if not prompt_text:
        return None
    for pattern in _VIEW_NAME_PATTERNS:
        match = re.search(pattern, prompt_text, flags=re.IGNORECASE)
        if match:
            # Drop brackets/quotes and any server/database/schema qualifier, so
            # "[dbo].[MY_VIEW]" and "MY_VIEW" both resolve to MY_VIEW.
            raw = match.group("name").strip().rstrip(";")
            cleaned = raw.replace("[", "").replace("]", "").replace('"', "")
            segments = [s.strip() for s in cleaned.split(".") if s.strip()]
            name = segments[-1] if segments else cleaned
            if name and name.upper() not in _NAME_STOPWORDS:
                return name
    return None


def resolve_view_name(prompt_text: str, *, module: str = "") -> str:
    """
    Resolve the one view name for this run.

    Priority: the name stated in the prompt text, else the module default.

    Raises:
        ValueError: when neither the prompt nor a known module supplies a name,
            since generating an unnamed object is never correct.
    """
    name = extract_view_name(prompt_text)
    if name:
        return name
    default = DEFAULT_VIEW_NAME_BY_MODULE.get((module or "").upper())
    if default:
        return default
    raise ValueError(
        "No view name found. State it in the prompt, e.g. "
        "\"create a view named MY_VIEW that ...\"."
    )


def derive_procedure_name(view_name: str) -> str:
    """Derive the loader-procedure name from the resolved view name."""
    base = view_name[:-5] if view_name.upper().endswith("_VIEW") else view_name
    return f"{base}_LOAD"


def resolve_document_id_column(prompt_text: str) -> str:
    """
    Resolve the column the loader filters ``@DocumentId`` against.

    Defaults to JE_HEADER_ID unless the prompt explicitly names another column.
    """
    if prompt_text:
        for pattern in _DOC_COLUMN_PATTERNS:
            match = re.search(pattern, prompt_text, flags=re.IGNORECASE)
            if match:
                col = match.group("col").strip().upper()
                if col not in _NAME_STOPWORDS:
                    return col
    return DEFAULT_DOCUMENT_ID_COLUMN


# ── Predefined per-module requirements ────────────────────────────────────────
# Each states its view name explicitly in the text; resolve_view_name() reads it
# back out. Served to the UI via GET /api/prompts.
PREDEFINED_REQUIREMENTS = {
    "AP": """Create a view named OT_D365FNO_AP_VIEW that replicates Accounts Payable
transactions for SAP Central Finance.

Scope — cover these AP business scenarios, one UNION ALL branch per scenario:
  * Vendor invoice accounting lines (LINE_TYPE = 'LINE')
  * Vendor liability / credit postings (LINE_TYPE = 'CREDIT')
  * Product / input tax lines (LINE_TYPE = 'PRDTAX')
  * Withholding tax lines (LINE_TYPE = 'WHTAX')
  * Vendor payment clearing lines (LINE_TYPE = 'CLEARING')
  * Withholding tax clearing lines (LINE_TYPE = 'WHT_CLEARING')
  * Document field changes (LINE_TYPE = 'DOC_CHANGE')

Source the data primarily from the vendor transaction and vendor invoice journal
tables, joined to the ledger, main account, and financial dimension tables via the
documented foreign keys. Genuinely populate the AP-specific columns (vendor number,
withholding tax, payment terms, discount terms); emit NULL for columns belonging to
other modules.""",

    "AR": """Create a view named OT_D365FNO_AR_VIEW that replicates Accounts Receivable
transactions for SAP Central Finance.

Scope — cover these AR business scenarios, one UNION ALL branch per scenario:
  * Customer invoice accounting lines (LINE_TYPE = 'LINE')
  * Customer receivable / debit postings (LINE_TYPE = 'DEBIT')
  * Output / sales tax lines (LINE_TYPE = 'PRDTAX')
  * Customer payment clearing lines (LINE_TYPE = 'CLEARING')
  * Document field changes (LINE_TYPE = 'DOC_CHANGE')

Source the data primarily from the customer transaction and customer invoice journal
tables, joined to the ledger, main account, and financial dimension tables via the
documented foreign keys. Genuinely populate the AR-specific columns (customer number,
product tax, due date, payment terms); emit NULL for columns belonging to other
modules.""",

    "GL": """Create a view named OT_D365FNO_GL_VIEW that replicates General Ledger
transactions for SAP Central Finance.

Scope — cover these GL business scenarios, one UNION ALL branch per scenario:
  * General journal accounting lines (LINE_TYPE = 'LINE')
  * CO-PA characteristic lines (LINE_TYPE = 'COPA')
  * Document field changes (LINE_TYPE = 'DOC_CHANGE')

Source the data primarily from the general journal entry and general journal account
entry tables, joined to the ledger, fiscal calendar period, main account, and
financial dimension tables via the documented foreign keys. Genuinely populate the
GL-specific columns (discount amounts, discount and due days); emit NULL for columns
belonging to other modules.""",
}


def get_predefined_requirement(module: str) -> str:
    """Return the canonical predefined requirement text for a module."""
    return PREDEFINED_REQUIREMENTS.get(module.upper(), "")


_SYSTEM = SystemMessagePromptTemplate.from_template(
    """You are ERPForge, an expert T-SQL generator for SAP Central Finance migrations.

Your task: given a source D365 F&O database schema and SAP SLT target field definitions,
identify which source tables and columns map to the SLT fields, and generate a production
T-SQL view that populates those SLT fields.

Hard rules:
  1. Return raw SQL only. No Markdown fences, no prose.
  2. Use the EXACT object name you are given. Never abbreviate it, never rename it,
     never add or remove a prefix or suffix, never change its casing. The generated
     object name is checked programmatically and a mismatch fails validation.
  3. Every concatenation mixing numeric (RECID, BIGINT, INT) with string must use
     CAST(<expr> AS NVARCHAR(MAX)).
  4. Use the supplied business-readable column aliases exactly as given.
  5. Add an inline comment on every column: -- <D365.table.column> -> <SLT.field> -> <SAP.target>
  6. Prefer LEFT JOIN unless the column is NOT NULL and required for join correctness.
  7. End every CREATE statement with GO.
  8. If a required SLT field has no obvious source column, use NULL AS <alias> with a comment.
"""
)


REPLICATION_VIEW_GENERATION_PROMPT = ChatPromptTemplate.from_messages([
    _SYSTEM,
    ("human", """Generate a T-SQL replication view for module {module}.

=== MANDATORY OBJECT NAME ===
The view MUST be created with this exact name, character for character:

    {object_name}

The first statement of your output must therefore begin:

    CREATE OR ALTER VIEW {object_name} AS

Do not invent, shorten, translate, or otherwise alter this name. The emitted name
is compared against {object_name} programmatically; any difference fails validation
and the run is rejected.

Business requirement — this determines WHICH source tables and columns you extract:
{requirement}

=== MANDATORY OUTPUT COLUMN SHAPE ===
Every branch must select these columns, in exactly this order. Columns this module
does not source must still be emitted as `NULL AS <alias>` so the shape is identical
across modules — a shared staging table is loaded from this view with SELECT *.
Columns marked SOURCE are the ones you must genuinely populate for {module};
columns marked NULL-PAD belong to other modules.
{column_schema}

=== SOURCE DATABASE SCHEMA (all available tables) ===
These are the tables in the D365 source database with their columns.
Choose the ones the business requirement above actually calls for.
Do not use tables that are unrelated to {module} financial transactions.
{source_tables}

=== DOCUMENTED FK RELATIONSHIPS ===
Use these join paths — do not guess joins:
{join_hints}

=== ENRICHED COLUMN MAPPINGS (from RAG) ===
Pre-identified source-to-SLT mappings to guide you:
{enriched_mappings}

=== LINE_TYPE values for {module} ===
Each UNION ALL branch must set LINE_TYPE to one of these literal values.
LINE_TYPE is carried downstream as an ordinary column:
{line_types}

=== REQUIRED STRUCTURE ===
  * CREATE OR ALTER VIEW {object_name} AS
  * UNION ALL of one SELECT branch per business scenario / LINE_TYPE
  * Every branch selects the full column list above, in the same order
  * VIEW_DEFINITION = descriptive literal string per branch
  * LINE_TYPE = literal string per branch (from list above)
  * COMPANY_CODE = UPPER(DATAAREAID source column)
  * JE_HEADER_ID = voucher key + DATAAREAID with explicit CAST
  * Inline mapping comments on every column
  * GO at the end

Return only the T-SQL, nothing else.
"""),
])


LOADER_PROCEDURE_GENERATION_PROMPT = ChatPromptTemplate.from_messages([
    _SYSTEM,
    ("human", """Generate a T-SQL stored procedure that loads rows from the view
{view_name} into the staging table {staging_table}.

=== MANDATORY OBJECT NAMES ===
Procedure name, exactly:  {procedure_name}
Source view, exactly:     {view_name}
Target table, exactly:    {staging_table}

These names are checked programmatically. Do not alter them in any way.

Module: {module}

=== EXACT REQUIRED SHAPE ===
The procedure body is a single INSERT ... SELECT * ... WHERE. Generate exactly this
shape and nothing more elaborate:

    INSERT INTO {staging_table}
    SELECT * FROM {view_name}
    WHERE (@FromDate    IS NULL OR {date_column} >= @FromDate)
      AND (@ToDate      IS NULL OR {date_column} <= @ToDate)
      AND (@DocumentId  IS NULL OR {doc_column} = @DocumentId)

Rules:
  * All three parameters are optional and nullable. When a parameter is NULL its
    filter must not apply, so the procedure can run unfiltered, date-range-only,
    document-id-only, or both.
  * Filter dates against {date_column}. Filter the document id against {doc_column}.
  * Use SELECT * — the view and {staging_table} share an identical column shape.
  * Do NOT branch on LINE_TYPE. Do NOT route rows into any /1LT/CF_E_* table.
    LINE_TYPE is copied through as an ordinary column.
  * Do NOT deduplicate headers into a separate header table.
  * {staging_table} is shared by the AP, AR and GL loaders and has no module
    discriminator column — the module is implied by VIEW_DEFINITION.

Required structure:
  * CREATE OR ALTER PROCEDURE {procedure_name}
      @FromDate    DATETIME2     = NULL,
      @ToDate      DATETIME2     = NULL,
      @DocumentId  NVARCHAR(100) = NULL
    AS
  * BEGIN ... END with a TRY/CATCH block
  * SET XACT_ABORT ON; SET NOCOUNT ON;
  * The single INSERT ... SELECT * ... WHERE shown above
  * CATCH: RAISERROR severity 16, re-raise the original error message
  * GO at the end

Return only the T-SQL, nothing else.
"""),
])


FIELD_MAPPING_REFINEMENT_PROMPT = ChatPromptTemplate.from_messages([
    _SYSTEM,
    ("human", """Refine this candidate D365-to-SLT field mapping and return valid JSON:

{{"d365_column": str, "slt_field": str, "sap_target": str,
  "confidence": float, "rationale": str}}

Candidate:
{candidate_json}

Available SLT fields:
{slt_field_list}

Consultant context:
{consultant_context}

Return JSON only. No prose. No fences.
"""),
])


JOIN_PATH_REASONING_PROMPT = ChatPromptTemplate.from_messages([
    _SYSTEM,
    ("human", """Propose join paths for a T-SQL view given this sub-graph.

Source tables and primary keys:
{tables_and_keys}

FK edges:
{fk_edges}

Required output columns and owning tables:
{required_columns}

Return JSON only:
{{"joins": [{{"from_table": str, "from_column": str,
              "to_table": str, "to_column": str,
              "join_type": "LEFT" or "INNER"}}],
  "notes": str}}
"""),
])
