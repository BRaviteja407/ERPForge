"""
Per-module business-readable view column schemas.

Mirror the conventions used by the existing insightsoftware reference views
(OT_D365FNO_AP_VIEW, OT_D365FNO_GL_VIEW, CUSTOMER_BALANCES) so consultants
recognise the output shape immediately. Each entry carries the SLT field it
maps to and the ACDOCA/BSEG/BSET/WITH_ITEM target so the generator can drop
inline mapping comments next to every column.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional


@dataclass(frozen=True)
class ViewColumn:
    alias: str                                  # business-readable column alias
    description: str
    slt_field: str                              # e.g. "/1LT/CF_E_HEADER.UNIQUE_ID"
    sap_target: str                             # e.g. "ACDOCA.AWKEY"
    required: bool = False
    typical_source: Optional[str] = None        # how the consultant normally derives it
    type_safe_pattern: Optional[str] = None     # safe concat pattern when applicable


# ---------- Shared core columns (every replication view) ----------
SHARED_CORE: List[ViewColumn] = [
    ViewColumn("VIEW_DEFINITION", "Human-readable name of the UNION ALL branch",
               "n/a", "n/a", required=True,
               typical_source="String literal per scenario (e.g. 'Purchase Invoices Expense Lines')."),

    ViewColumn("JE_HEADER_ID", "Journal entry header identifier",
               "/1LT/CF_E_HEADER.UNIQUE_ID", "BKPF.AWKEY", required=True,
               typical_source="<header_recid>:<dataareaid>",
               type_safe_pattern="CAST(GE.RECID AS NVARCHAR) + ':' + UPPER(GE.SUBLEDGERVOUCHERDATAAREAID)"),

    ViewColumn("JE_LINE_NUM", "Journal entry line number",
               "/1LT/CF_E_ACCT.DOC_LINE_NO", "ACDOCA.DOCLN", required=True,
               typical_source="Line-table RECID",
               type_safe_pattern="CAST(GAE.RECID AS NVARCHAR)"),

    ViewColumn("JE_CATEGORY", "Journal entry category (D365 transaction type)",
               "/1LT/CF_E_HEADER.DOC_TYPE", "BKPF.BLART"),

    ViewColumn("JE_SOURCE", "Source module marker (AP, AR, GL, etc.)",
               "/1LT/CF_E_HEADER.TCODE", "BKPF.TCODE"),

    ViewColumn("HEADER_DESCRIPTION", "Document header text",
               "/1LT/CF_E_HEADER.DOC_HEADER_TEXT", "BKPF.BKTXT"),

    ViewColumn("EFFECTIVE_DATE", "Document date",
               "/1LT/CF_E_HEADER.DOC_DATE", "BKPF.BLDAT"),

    ViewColumn("POSTED_DATE", "Posting date",
               "/1LT/CF_E_HEADER.POSTG_DATE", "BKPF.BUDAT", required=True),

    ViewColumn("DOCUMENT_CURRENCY_CODE", "Document currency ISO",
               "/1LT/CF_E_HEADER.DOC_CURR", "BKPF.WAERS", required=True),

    ViewColumn("COMPANY_CURRENCY_CODE", "Local (company-code) currency ISO",
               "/1LT/CF_E_HEADER.LOCAL_CURR", "BKPF.HWAER"),

    ViewColumn("FISCAL_YEAR", "Fiscal year",
               "/1LT/CF_E_HEADER.FISC_YEAR", "BKPF.GJAHR", required=True),

    ViewColumn("FISCAL_PERIOD", "Fiscal period (month)",
               "/1LT/CF_E_HEADER.FISC_PERIOD", "BKPF.MONAT"),

    ViewColumn("COMPANY_CODE", "Company code",
               "/1LT/CF_E_HEADER.COMP_CODE", "BKPF.BUKRS", required=True,
               typical_source="D365 DATAAREAID, upper-cased.",
               type_safe_pattern="UPPER(GE.SUBLEDGERVOUCHERDATAAREAID)"),

    ViewColumn("LINE_DESCRIPTION", "Line-level free text",
               "/1LT/CF_E_ACCT.ITEM_TEXT", "ACDOCA.SGTXT"),

    ViewColumn("COST_CENTER", "Cost centre",
               "/1LT/CF_E_ACCT.COST_CENTER", "ACDOCA.RCNTR"),

    ViewColumn("PROFIT_CENTER", "Profit centre",
               "/1LT/CF_E_ACCT.PROFIT_CENTER", "ACDOCA.PRCTR"),

    ViewColumn("NATURAL_ACCOUNT", "Natural GL account",
               "/1LT/CF_E_ACCT.GL_ACCOUNT", "ACDOCA.HKONT", required=True),

    ViewColumn("LINE_TYPE", "Logical line classifier driving CF_E_* routing",
               "/1LT/CF_E_ACCT.LINE_TYPE", "n/a (synthetic)", required=True,
               typical_source="String literal per UNION ALL branch."),

    ViewColumn("REFERENCE_DOCUMENT_NO", "Reference document",
               "/1LT/CF_E_HEADER.REFERENCE", "BKPF.XBLNR"),

    ViewColumn("AMT_DOCUMENT_CURR", "Amount in document currency",
               "/1LT/CF_E_ACCT.AMT_DOC_CURR", "ACDOCA.WSL", required=True),

    ViewColumn("AMT_COMP_CODE_CURR", "Amount in local (company-code) currency",
               "/1LT/CF_E_ACCT.AMT_LOCAL_CURR", "ACDOCA.HSL", required=True),

    ViewColumn("OBJECT_KEY_REVERSAL", "Reversal pointer for cancellations",
               "/1LT/CF_E_HEADER.REVERSAL_DOC", "BKPF.STBLG"),

    ViewColumn("OBJECT_KEY", "Object key (typically equal to JE_HEADER_ID)",
               "/1LT/CF_E_HEADER.UNIQUE_ID", "BKPF.AWKEY", required=True),

    ViewColumn("FI_MODULE", "FI sub-module marker (AP/AR/GL)",
               "n/a", "n/a", required=True,
               typical_source="String literal — must equal the module being generated."),

    ViewColumn("LEDGER_TYPE", "Ledger type code",
               "/1LT/CF_E_HEADER.LEDGER_GROUP", "BKPF.LDGRP"),

    ViewColumn("USERNAME", "Created-by user",
               "/1LT/CF_E_HEADER.USERNAME", "BKPF.USNAM"),
]


# ---------- AP-specific additions ----------
AP_EXTRA: List[ViewColumn] = [
    ViewColumn("VENDOR_NUMBER", "Globally unique vendor identifier per company",
               "/1LT/CF_E_CREDIT.VENDOR_ID", "ACDOCA.LIFNR", required=True,
               typical_source="Vendor account + company code, upper-cased.",
               type_safe_pattern="UPPER(RIGHT(CIJ.INVOICEACCOUNT, 6) + '_' + CIJ.DATAAREAID_COPY)"),
    ViewColumn("PRDTAX_CODE", "Product tax code",
               "/1LT/CF_E_PRDTAX.TAX_CODE", "BSET.MWSKZ"),
    ViewColumn("WITHHOLDING_TAX_CODE", "Withholding tax code",
               "/1LT/CF_E_WHTAX.WHT_CODE", "WITH_ITEM.WT_WITHCD"),
    ViewColumn("DOC_TAXABLE_AMOUNT", "Taxable amount in document currency",
               "/1LT/CF_E_PRDTAX.TAX_BASE_DOC", "BSET.FWBAS"),
    ViewColumn("COMP_TAXABLE_AMOUNT", "Taxable amount in company-code currency",
               "/1LT/CF_E_PRDTAX.TAX_BASE_LOC", "BSET.HWBAS"),
    ViewColumn("ALLOC_NO", "Assignment number",
               "/1LT/CF_E_CREDIT.ALLOC_NO", "BSEG.ZUONR"),
    ViewColumn("CLEARING_DATE", "Clearing date",
               "/1LT/CF_E_CREDIT.CLEARING_DATE", "BSEG.AUGDT"),
    ViewColumn("DISCOUNT_FIRST_DUE_DAYS", "Cash discount days 1",
               "/1LT/CF_E_CREDIT.DISCOUNT_FIRST_DAYS", "BSEG.ZBD1T"),
    ViewColumn("DISCOUNT_FIRST_PERCENT", "Cash discount percent 1",
               "/1LT/CF_E_CREDIT.DISCOUNT_FIRST_PCT", "BSEG.ZBD1P"),
    ViewColumn("NET_DUE_DATE", "Net due date",
               "/1LT/CF_E_DEBIT.DUE_DATE", "BSEG.ZFBDT"),
    ViewColumn("PAYMENT_TERM", "Payment terms key",
               "/1LT/CF_E_CREDIT.PAYMENT_TERM", "BSEG.ZTERM"),
    ViewColumn("PAYMENT_BLOCK_KEY", "Payment block key",
               "/1LT/CF_E_CREDIT.PAYMENT_BLOCK_KEY", "BSEG.ZLSPR"),
    ViewColumn("NET_TERMS", "Net term days",
               "/1LT/CF_E_CREDIT.NET_DUE_DAYS", "BSEG.ZBD3T"),
    ViewColumn("BASELINE_DATE", "Baseline date for due-date calc",
               "/1LT/CF_E_CREDIT.BASELINE_DATE", "BSEG.ZFBDT"),
    ViewColumn("GLO_DATE1", "Globalisation date 1 (country-specific)", "n/a", "n/a"),
    ViewColumn("GLO_DATE2", "Globalisation date 2", "n/a", "n/a"),
    ViewColumn("GLO_DATE3", "Globalisation date 3", "n/a", "n/a"),
    ViewColumn("GLO_DATE4", "Globalisation date 4", "n/a", "n/a"),
    ViewColumn("GLO_DATE5", "Globalisation date 5", "n/a", "n/a"),
]


# ---------- AR-specific additions ----------
AR_EXTRA: List[ViewColumn] = [
    ViewColumn("CUSTOMER_NUMBER", "Globally unique customer identifier per company",
               "/1LT/CF_E_DEBIT.CUSTOMER_ID", "ACDOCA.KUNNR", required=True,
               typical_source="Customer account + company code, upper-cased.",
               type_safe_pattern="UPPER(RIGHT(CT.ACCOUNTNUM, 6) + '_' + CT.DATAAREAID_COPY)"),
    ViewColumn("PRDTAX_CODE", "Product tax code",
               "/1LT/CF_E_PRDTAX.TAX_CODE", "BSET.MWSKZ"),
    ViewColumn("DOC_TAXABLE_AMOUNT", "Taxable amount in document currency",
               "/1LT/CF_E_PRDTAX.TAX_BASE_DOC", "BSET.FWBAS"),
    ViewColumn("COMP_TAXABLE_AMOUNT", "Taxable amount in local currency",
               "/1LT/CF_E_PRDTAX.TAX_BASE_LOC", "BSET.HWBAS"),
    ViewColumn("ALLOC_NO", "Assignment number",
               "/1LT/CF_E_DEBIT.ALLOC_NO", "BSEG.ZUONR"),
    ViewColumn("CLEARING_DATE", "Clearing date",
               "/1LT/CF_E_DEBIT.CLEARING_DATE", "BSEG.AUGDT"),
    ViewColumn("DUE_DATE", "Net due date",
               "/1LT/CF_E_DEBIT.DUE_DATE", "BSEG.ZFBDT"),
    ViewColumn("PAYMENT_TERM", "Payment terms key",
               "/1LT/CF_E_DEBIT.PAYMENT_TERM", "BSEG.ZTERM"),
    ViewColumn("PAYMENT_BLOCK_KEY", "Payment block key",
               "/1LT/CF_E_DEBIT.PAYMENT_BLOCK_KEY", "BSEG.ZLSPR"),
    ViewColumn("BASELINE_DATE", "Baseline date for due-date calc",
               "/1LT/CF_E_DEBIT.BASELINE_DATE", "BSEG.ZFBDT"),
]


# ---------- GL-specific additions ----------
GL_EXTRA: List[ViewColumn] = [
    ViewColumn("DISCOUNT_DUE_DATE", "Discount due date", "n/a", "n/a"),
    ViewColumn("DISCOUNT_AMOUNT_TRANS", "Discount amount in transaction currency", "n/a", "n/a"),
    ViewColumn("DISCOUNT_AMOUNT_LOCAL", "Discount amount in local currency", "n/a", "n/a"),
    ViewColumn("PAYMENT_TERM", "Payment terms key", "/1LT/CF_E_CREDIT.PAYMENT_TERM", "BSEG.ZTERM"),
    ViewColumn("DISCOUNT_DAYS", "Discount days", "/1LT/CF_E_CREDIT.DISCOUNT_FIRST_DAYS", "BSEG.ZBD1T"),
    ViewColumn("DUE_DAYS", "Due days", "/1LT/CF_E_CREDIT.NET_DUE_DAYS", "BSEG.ZBD3T"),
    ViewColumn("BASELINE_DATE", "Baseline date", "/1LT/CF_E_CREDIT.BASELINE_DATE", "BSEG.ZFBDT"),
]


# Columns each module actually sources from its own tables.
MODULE_NATIVE_COLUMNS: Dict[str, List[ViewColumn]] = {
    "AP": SHARED_CORE + AP_EXTRA,
    "AR": SHARED_CORE + AR_EXTRA,
    "GL": SHARED_CORE + GL_EXTRA,
}

# Retained for backwards compatibility with callers that want the native shape.
VIEW_COLUMN_SCHEMAS = MODULE_NATIVE_COLUMNS


def _dedupe_by_alias(columns: List[ViewColumn]) -> List[ViewColumn]:
    seen: set = set()
    out: List[ViewColumn] = []
    for col in columns:
        if col.alias not in seen:
            seen.add(col.alias)
            out.append(col)
    return out


# ---------- Unified view shape ----------
# Every generated view emits THIS list, in THIS order, for every module.
# Columns a module does not source are emitted as ``NULL AS <alias>``.
#
# Why: the loader procedure is `INSERT INTO source_stg SELECT * FROM <view>`
# against a single shared staging table. `SELECT *` requires one fixed column
# shape, and the native shapes differ (AP 45 / AR 36 / GL 33, only 28 common).
# Padding to the 52-column union is what makes one shared source_stg possible.
# See SPEC.md Section 11.3.
UNIFIED_VIEW_COLUMNS: List[ViewColumn] = _dedupe_by_alias(
    SHARED_CORE + AP_EXTRA + AR_EXTRA + GL_EXTRA
)

_NATIVE_ALIASES: Dict[str, set] = {
    module: {c.alias for c in cols} for module, cols in MODULE_NATIVE_COLUMNS.items()
}


def _validate_module(module: str) -> str:
    module = module.upper()
    if module not in MODULE_NATIVE_COLUMNS:
        raise ValueError(
            f"Unknown module: {module!r}. Valid: {list(MODULE_NATIVE_COLUMNS)}"
        )
    return module


def get_unified_columns() -> List[ViewColumn]:
    """The single 52-column shape every module view must emit, in order."""
    return UNIFIED_VIEW_COLUMNS


def is_native(module: str, alias: str) -> bool:
    """True when ``module`` genuinely sources ``alias`` from its own tables."""
    return alias in _NATIVE_ALIASES[_validate_module(module)]


def get_native_columns(module: str) -> List[ViewColumn]:
    """Only the columns this module actually sources (no NULL padding)."""
    return MODULE_NATIVE_COLUMNS[_validate_module(module)]


def get_column_schema(module: str) -> List[ViewColumn]:
    """
    Return the full column list a module's view must emit.

    This is the UNIFIED 52-column shape — not just the module's native columns —
    because every view feeds one shared ``source_stg`` table via ``SELECT *``.
    """
    _validate_module(module)
    return UNIFIED_VIEW_COLUMNS


def get_required_columns(module: str) -> List[str]:
    """
    Aliases that MUST be genuinely populated in a generated view.

    Deliberately native-only: a GL view is not required to populate
    VENDOR_NUMBER, since it emits that column as NULL padding.
    """
    module = _validate_module(module)
    return [
        c.alias for c in MODULE_NATIVE_COLUMNS[module]
        if c.required and c.alias in _NATIVE_ALIASES[module]
    ]
