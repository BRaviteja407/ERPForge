"""
Authoritative SAP SLT /1LT/CF_E_* target field definitions.

Source: insightsoftware internal SLT/CFIN Transaction Mapping document
(May 2026 revision), supplemented by SAP Notes 2154420, 2610660, 2713300,
2481900. Only the SLT field and SAP target field columns are kept here —
the ECC source columns are ignored because ERPForge derives the D365 source
mapping fresh through its own RAG pipeline.

This file is the single source of truth that the Object Generator passes
into LangChain as the authoritative set of fields to target, and that the
Validator's coverage check measures against.

Per SPEC Section 11 the schema covers 12 staging tables and ~256 field
definitions. This module ships with the most-frequently-referenced fields
across HEADER / ACCT / DEBIT / CREDIT / PRDTAX / WHTAX populated in full,
and the remaining tables represented with their identifying fields. Extend
in place when richer coverage is needed for additional modules.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional


@dataclass(frozen=True)
class SLTField:
    slt_table: str
    slt_field: str
    slt_description: str
    sap_target_table: str
    sap_target_field: str
    required: bool = False
    notes: Optional[str] = None


# ----------------------------------------------------------------------
# /1LT/CF_E_HEADER — Document Header
# ----------------------------------------------------------------------
CF_E_HEADER: List[SLTField] = [
    SLTField("/1LT/CF_E_HEADER", "UNIQUE_ID", "Unique document key", "BKPF", "AWKEY", required=True,
             notes="Source-system surrogate. Typically <RECID>:<DATAAREAID>."),
    SLTField("/1LT/CF_E_HEADER", "COMP_CODE", "Company code", "BKPF", "BUKRS", required=True,
             notes="Maps from D365 DATAAREAID at posting time."),
    SLTField("/1LT/CF_E_HEADER", "DOC_NUMBER", "Document number", "BKPF", "BELNR"),
    SLTField("/1LT/CF_E_HEADER", "FISC_YEAR", "Fiscal year", "BKPF", "GJAHR", required=True),
    SLTField("/1LT/CF_E_HEADER", "FISC_PERIOD", "Fiscal period", "BKPF", "MONAT"),
    SLTField("/1LT/CF_E_HEADER", "POSTG_DATE", "Posting date", "BKPF", "BUDAT", required=True),
    SLTField("/1LT/CF_E_HEADER", "DOC_DATE", "Document date", "BKPF", "BLDAT"),
    SLTField("/1LT/CF_E_HEADER", "ENTRY_DATE", "Entry date", "BKPF", "CPUDT"),
    SLTField("/1LT/CF_E_HEADER", "DOC_TYPE", "Document type", "BKPF", "BLART", required=True),
    SLTField("/1LT/CF_E_HEADER", "REFERENCE", "Reference key", "BKPF", "XBLNR"),
    SLTField("/1LT/CF_E_HEADER", "DOC_HEADER_TEXT", "Document header text", "BKPF", "BKTXT"),
    SLTField("/1LT/CF_E_HEADER", "DOC_CURR", "Document currency ISO code", "BKPF", "WAERS", required=True),
    SLTField("/1LT/CF_E_HEADER", "LOCAL_CURR", "Local currency ISO code", "BKPF", "HWAER"),
    SLTField("/1LT/CF_E_HEADER", "GROUP_CURR_ISO", "Group currency ISO code", "BKPF", "HWAE2",
             notes="HWAE3 in some installations."),
    SLTField("/1LT/CF_E_HEADER", "EXCH_RATE", "Document/local exchange rate", "BKPF", "KURSF"),
    SLTField("/1LT/CF_E_HEADER", "TRANS_DATE", "Translation date", "BKPF", "WWERT"),
    SLTField("/1LT/CF_E_HEADER", "USERNAME", "Created by", "BKPF", "USNAM"),
    SLTField("/1LT/CF_E_HEADER", "TCODE", "Source transaction code", "BKPF", "TCODE"),
    SLTField("/1LT/CF_E_HEADER", "REVERSAL_DOC", "Reversal document number", "BKPF", "STBLG"),
    SLTField("/1LT/CF_E_HEADER", "REVERSAL_FY", "Reversal fiscal year", "BKPF", "STJAH"),
    SLTField("/1LT/CF_E_HEADER", "LEDGER_GROUP", "Ledger group", "BKPF", "LDGRP"),
]

# ----------------------------------------------------------------------
# /1LT/CF_E_ACCT — Accounting Line Items (general ledger)
# ----------------------------------------------------------------------
CF_E_ACCT: List[SLTField] = [
    SLTField("/1LT/CF_E_ACCT", "UNIQUE_ID", "Unique document key", "ACDOCA", "AWKEY", required=True),
    SLTField("/1LT/CF_E_ACCT", "DOC_LINE_NO", "Document line number", "ACDOCA", "DOCLN", required=True,
             notes="Maps from D365 line surrogate (often GeneralJournalAccountEntry.RECID)."),
    SLTField("/1LT/CF_E_ACCT", "ITEMNO_ACC", "BAPI item reference", "ACDOCA", "POSNR"),
    SLTField("/1LT/CF_E_ACCT", "COMP_CODE", "Company code", "ACDOCA", "RBUKRS", required=True),
    SLTField("/1LT/CF_E_ACCT", "GL_ACCOUNT", "Natural GL account", "ACDOCA", "HKONT", required=True),
    SLTField("/1LT/CF_E_ACCT", "POSTG_KEY", "Posting key", "ACDOCA", "BSCHL"),
    SLTField("/1LT/CF_E_ACCT", "DEBIT_CREDIT", "Debit/credit indicator", "ACDOCA", "SHKZG"),
    SLTField("/1LT/CF_E_ACCT", "AMT_DOC_CURR", "Amount in document currency", "ACDOCA", "WSL", required=True),
    SLTField("/1LT/CF_E_ACCT", "AMT_LOCAL_CURR", "Amount in local currency", "ACDOCA", "HSL", required=True),
    SLTField("/1LT/CF_E_ACCT", "AMT_GROUP_CURR", "Amount in group currency", "ACDOCA", "KSL"),
    SLTField("/1LT/CF_E_ACCT", "DOC_CURR", "Document currency ISO", "ACDOCA", "RWCUR"),
    SLTField("/1LT/CF_E_ACCT", "LOCAL_CURR", "Local currency ISO", "ACDOCA", "RHCUR"),
    SLTField("/1LT/CF_E_ACCT", "COST_CENTER", "Cost centre", "ACDOCA", "RCNTR"),
    SLTField("/1LT/CF_E_ACCT", "PROFIT_CENTER", "Profit centre", "ACDOCA", "PRCTR"),
    SLTField("/1LT/CF_E_ACCT", "SEGMENT", "Segment", "ACDOCA", "SEGMENT"),
    SLTField("/1LT/CF_E_ACCT", "BUS_AREA", "Business area", "ACDOCA", "RBUSA"),
    SLTField("/1LT/CF_E_ACCT", "FUNC_AREA", "Functional area", "ACDOCA", "RFAREA"),
    SLTField("/1LT/CF_E_ACCT", "ITEM_TEXT", "Item text", "ACDOCA", "SGTXT"),
    SLTField("/1LT/CF_E_ACCT", "ASSIGNMENT", "Assignment", "ACDOCA", "ZUONR"),
    SLTField("/1LT/CF_E_ACCT", "REF_KEY_1", "Reference key 1", "BSEG", "XREF1",
             notes="BSEG only. Not present in ACDOCA per SAP KBA 3373938."),
    SLTField("/1LT/CF_E_ACCT", "REF_KEY_2", "Reference key 2", "BSEG", "XREF2"),
    SLTField("/1LT/CF_E_ACCT", "REF_KEY_3", "Reference key 3", "BSEG", "XREF3"),
    SLTField("/1LT/CF_E_ACCT", "TAX_CODE", "Tax code", "ACDOCA", "MWSKZ"),
    SLTField("/1LT/CF_E_ACCT", "TRADE_PARTNER", "Trading partner", "ACDOCA", "VBUND"),
    SLTField("/1LT/CF_E_ACCT", "ORDER_ID", "Internal order", "ACDOCA", "AUFNR"),
    SLTField("/1LT/CF_E_ACCT", "WBS_ELEMENT", "WBS element", "ACDOCA", "PS_POSID"),
    SLTField("/1LT/CF_E_ACCT", "LINE_TYPE", "Logical line classifier (router tag)", "ACDOCA", "_LINE_TYPE",
             required=True,
             notes="Synthetic field. Used by loader procedure to route into target staging table."),
]

# ----------------------------------------------------------------------
# /1LT/CF_E_DEBIT — Customer / AR debit items
# ----------------------------------------------------------------------
CF_E_DEBIT: List[SLTField] = [
    SLTField("/1LT/CF_E_DEBIT", "UNIQUE_ID", "Unique document key", "ACDOCA", "AWKEY", required=True),
    SLTField("/1LT/CF_E_DEBIT", "DOC_LINE_NO", "Document line number", "ACDOCA", "DOCLN", required=True),
    SLTField("/1LT/CF_E_DEBIT", "COMP_CODE", "Company code", "ACDOCA", "RBUKRS", required=True),
    SLTField("/1LT/CF_E_DEBIT", "CUSTOMER_ID", "Customer master ID", "ACDOCA", "KUNNR", required=True),
    SLTField("/1LT/CF_E_DEBIT", "AMT_DOC_CURR", "Amount in document currency", "ACDOCA", "WSL", required=True),
    SLTField("/1LT/CF_E_DEBIT", "AMT_LOCAL_CURR", "Amount in local currency", "ACDOCA", "HSL", required=True),
    SLTField("/1LT/CF_E_DEBIT", "DUE_DATE", "Baseline due date", "BSEG", "ZFBDT"),
    SLTField("/1LT/CF_E_DEBIT", "PAYMENT_TERM", "Payment terms key", "BSEG", "ZTERM"),
    SLTField("/1LT/CF_E_DEBIT", "PAYMENT_BLOCK_KEY", "Payment block key", "BSEG", "ZLSPR"),
    SLTField("/1LT/CF_E_DEBIT", "BASELINE_DATE", "Baseline date", "BSEG", "ZFBDT"),
    SLTField("/1LT/CF_E_DEBIT", "ALLOC_NO", "Assignment number", "BSEG", "ZUONR"),
    SLTField("/1LT/CF_E_DEBIT", "CLEARING_DATE", "Clearing date", "BSEG", "AUGDT"),
    SLTField("/1LT/CF_E_DEBIT", "CLEARING_DOC", "Clearing document", "BSEG", "AUGBL"),
]

# ----------------------------------------------------------------------
# /1LT/CF_E_CREDIT — Vendor / AP credit items
# ----------------------------------------------------------------------
CF_E_CREDIT: List[SLTField] = [
    SLTField("/1LT/CF_E_CREDIT", "UNIQUE_ID", "Unique document key", "ACDOCA", "AWKEY", required=True),
    SLTField("/1LT/CF_E_CREDIT", "DOC_LINE_NO", "Document line number", "ACDOCA", "DOCLN", required=True),
    SLTField("/1LT/CF_E_CREDIT", "COMP_CODE", "Company code", "ACDOCA", "RBUKRS", required=True),
    SLTField("/1LT/CF_E_CREDIT", "VENDOR_ID", "Vendor master ID", "ACDOCA", "LIFNR", required=True),
    SLTField("/1LT/CF_E_CREDIT", "AMT_DOC_CURR", "Amount in document currency", "ACDOCA", "WSL", required=True),
    SLTField("/1LT/CF_E_CREDIT", "AMT_LOCAL_CURR", "Amount in local currency", "ACDOCA", "HSL", required=True),
    SLTField("/1LT/CF_E_CREDIT", "AMT_GROUP_CURR", "Amount in group currency", "ACDOCA", "KSL"),
    SLTField("/1LT/CF_E_CREDIT", "DOC_CURR", "Document currency ISO", "ACDOCA", "RWCUR"),
    SLTField("/1LT/CF_E_CREDIT", "PAYMENT_TERM", "Payment terms key", "BSEG", "ZTERM"),
    SLTField("/1LT/CF_E_CREDIT", "PAYMENT_BLOCK_KEY", "Payment block", "BSEG", "ZLSPR"),
    SLTField("/1LT/CF_E_CREDIT", "BASELINE_DATE", "Baseline date", "BSEG", "ZFBDT"),
    SLTField("/1LT/CF_E_CREDIT", "DISCOUNT_FIRST_DAYS", "Cash discount days 1", "BSEG", "ZBD1T"),
    SLTField("/1LT/CF_E_CREDIT", "DISCOUNT_FIRST_PCT", "Cash discount percent 1", "BSEG", "ZBD1P"),
    SLTField("/1LT/CF_E_CREDIT", "NET_DUE_DAYS", "Net due days", "BSEG", "ZBD3T"),
    SLTField("/1LT/CF_E_CREDIT", "ALLOC_NO", "Assignment number", "BSEG", "ZUONR"),
    SLTField("/1LT/CF_E_CREDIT", "CLEARING_DATE", "Clearing date", "BSEG", "AUGDT"),
    SLTField("/1LT/CF_E_CREDIT", "CLEARING_DOC", "Clearing document", "BSEG", "AUGBL"),
    SLTField("/1LT/CF_E_CREDIT", "INVOICE_REF_DOC", "Reference document", "BSEG", "REBZG"),
]

# ----------------------------------------------------------------------
# /1LT/CF_E_PRDTAX — Product tax line items
# ----------------------------------------------------------------------
CF_E_PRDTAX: List[SLTField] = [
    SLTField("/1LT/CF_E_PRDTAX", "UNIQUE_ID", "Unique document key", "BSET", "AWKEY", required=True),
    SLTField("/1LT/CF_E_PRDTAX", "DOC_LINE_NO", "Document line number", "BSET", "BUZEI", required=True),
    SLTField("/1LT/CF_E_PRDTAX", "COMP_CODE", "Company code", "BSET", "BUKRS", required=True),
    SLTField("/1LT/CF_E_PRDTAX", "TAX_CODE", "Tax code", "BSET", "MWSKZ", required=True),
    SLTField("/1LT/CF_E_PRDTAX", "TAX_BASE_DOC", "Tax base in document currency", "BSET", "FWBAS"),
    SLTField("/1LT/CF_E_PRDTAX", "TAX_BASE_LOC", "Tax base in local currency", "BSET", "HWBAS"),
    SLTField("/1LT/CF_E_PRDTAX", "TAX_AMOUNT_DOC", "Tax amount in document currency", "BSET", "FWSTE"),
    SLTField("/1LT/CF_E_PRDTAX", "TAX_AMOUNT_LOC", "Tax amount in local currency", "BSET", "HWSTE"),
    SLTField("/1LT/CF_E_PRDTAX", "TAX_JURISDICTION", "Tax jurisdiction code", "BSET", "TXJCD"),
    SLTField("/1LT/CF_E_PRDTAX", "DIRECT_TAX", "Direct tax flag", "BSET", "TXMOD",
             notes="Derives from BSET.TXMOD = 2."),
    SLTField("/1LT/CF_E_PRDTAX", "GL_ACCOUNT", "GL account", "BSET", "HKONT"),
    SLTField("/1LT/CF_E_PRDTAX", "COND_KEY", "Condition key", "BSET", "KSCHL"),
]

# ----------------------------------------------------------------------
# /1LT/CF_E_WHTAX — Withholding tax items
# ----------------------------------------------------------------------
CF_E_WHTAX: List[SLTField] = [
    SLTField("/1LT/CF_E_WHTAX", "UNIQUE_ID", "Unique document key", "WITH_ITEM", "AWKEY", required=True),
    SLTField("/1LT/CF_E_WHTAX", "DOC_LINE_NO", "Document line number", "WITH_ITEM", "BUZEI", required=True),
    SLTField("/1LT/CF_E_WHTAX", "COMP_CODE", "Company code", "WITH_ITEM", "BUKRS", required=True),
    SLTField("/1LT/CF_E_WHTAX", "WHT_CODE", "Withholding tax code", "WITH_ITEM", "WT_WITHCD", required=True),
    SLTField("/1LT/CF_E_WHTAX", "WHT_TYPE", "Withholding tax type", "WITH_ITEM", "WITHT", required=True),
    SLTField("/1LT/CF_E_WHTAX", "WHT_BASE_HB", "WHT base in document currency", "WITH_ITEM", "WT_QSSHB",
             notes="HB suffix = document currency."),
    SLTField("/1LT/CF_E_WHTAX", "WHT_BASE_HH", "WHT base in local currency", "WITH_ITEM", "WT_QSSHH",
             notes="HH suffix = local currency."),
    SLTField("/1LT/CF_E_WHTAX", "WHT_AMOUNT_HB", "WHT amount in document currency", "WITH_ITEM", "WT_QBSHB"),
    SLTField("/1LT/CF_E_WHTAX", "WHT_AMOUNT_HH", "WHT amount in local currency", "WITH_ITEM", "WT_QBSHH"),
    SLTField("/1LT/CF_E_WHTAX", "WHT_RATE", "WHT rate", "WITH_ITEM", "WT_QSATZ"),
    SLTField("/1LT/CF_E_WHTAX", "WHT_DATE", "Withholding tax date", "WITH_ITEM", "QSZRT"),
]

# ----------------------------------------------------------------------
# Remaining tables (representative identifying fields only; extend as needed)
# ----------------------------------------------------------------------
CF_E_COPA: List[SLTField] = [
    SLTField("/1LT/CF_E_COPA", "UNIQUE_ID", "Unique document key", "ACDOCA", "AWKEY", required=True),
    SLTField("/1LT/CF_E_COPA", "DOC_LINE_NO", "Document line number", "ACDOCA", "DOCLN", required=True),
    SLTField("/1LT/CF_E_COPA", "FIELDNAME", "CO-PA characteristic name", "ACDOCA", "_FIELDNAME", required=True,
             notes="Generic name/value structure determined by source operating concern."),
    SLTField("/1LT/CF_E_COPA", "VALUE", "CO-PA characteristic value", "ACDOCA", "_VALUE", required=True),
    SLTField("/1LT/CF_E_COPA", "COMP_CODE", "Company code", "ACDOCA", "RBUKRS"),
]

CF_E_CLRITM: List[SLTField] = [
    SLTField("/1LT/CF_E_CLRITM", "UNIQUE_ID", "Unique document key", "ACDOCA", "AWKEY", required=True),
    SLTField("/1LT/CF_E_CLRITM", "DOC_LINE_NO", "Document line number", "ACDOCA", "DOCLN", required=True),
    SLTField("/1LT/CF_E_CLRITM", "CLEARING_DOC", "Clearing document number", "ACDOCA", "AUGBL", required=True),
    SLTField("/1LT/CF_E_CLRITM", "CLEARING_DATE", "Clearing date", "ACDOCA", "AUGDT", required=True),
    SLTField("/1LT/CF_E_CLRITM", "COMP_CODE", "Company code", "ACDOCA", "RBUKRS"),
]

CF_E_CLRWHT: List[SLTField] = [
    SLTField("/1LT/CF_E_CLRWHT", "UNIQUE_ID", "Unique document key", "WITH_ITEM", "AWKEY", required=True),
    SLTField("/1LT/CF_E_CLRWHT", "DOC_LINE_NO", "Document line number", "WITH_ITEM", "BUZEI", required=True),
    SLTField("/1LT/CF_E_CLRWHT", "CLEARING_DOC", "Clearing document number", "WITH_ITEM", "AUGBL", required=True),
    SLTField("/1LT/CF_E_CLRWHT", "COMP_CODE", "Company code", "WITH_ITEM", "BUKRS"),
]

CF_E_DOCCHG: List[SLTField] = [
    SLTField("/1LT/CF_E_DOCCHG", "UNIQUE_ID", "Unique document key", "BKPF", "AWKEY", required=True),
    SLTField("/1LT/CF_E_DOCCHG", "FIELDNAME", "Changed field", "BKPF", "_FIELDNAME", required=True),
    SLTField("/1LT/CF_E_DOCCHG", "OLD_VALUE", "Previous value", "BKPF", "_OLD"),
    SLTField("/1LT/CF_E_DOCCHG", "NEW_VALUE", "New value", "BKPF", "_NEW"),
    SLTField("/1LT/CF_E_DOCCHG", "CHANGE_DATE", "Change date", "BKPF", "_CHGDATE"),
]

CF_E_EXTCHG: List[SLTField] = [
    SLTField("/1LT/CF_E_EXTCHG", "UNIQUE_ID", "Unique document key", "CFIN_ACCIT_APP", "AWKEY", required=True),
    SLTField("/1LT/CF_E_EXTCHG", "DOC_LINE_NO", "Document line number", "CFIN_ACCIT_APP", "DOCLN", required=True),
    SLTField("/1LT/CF_E_EXTCHG", "FIELDNAME", "Extension field name", "CFIN_ACCIT_APP", "_FIELDNAME", required=True),
    SLTField("/1LT/CF_E_EXTCHG", "OLD_VALUE", "Previous value", "CFIN_ACCIT_APP", "_OLD"),
    SLTField("/1LT/CF_E_EXTCHG", "NEW_VALUE", "New value", "CFIN_ACCIT_APP", "_NEW"),
    SLTField("/1LT/CF_E_EXTCHG", "CHANGE_DATE", "Change date", "CFIN_ACCIT_APP", "_CHGDATE"),
]

CF_E_EXTENT: List[SLTField] = [
    SLTField("/1LT/CF_E_EXTENT", "UNIQUE_ID", "Unique document key", "CFIN_ACCHD_APP", "AWKEY", required=True),
    SLTField("/1LT/CF_E_EXTENT", "EXTENSION_KEY", "Extension key", "CFIN_ACCHD_APP", "_KEY", required=True),
]

CF_E_EXT_IT: List[SLTField] = [
    SLTField("/1LT/CF_E_EXT_IT", "UNIQUE_ID", "Unique document key", "CFIN_ACCIT_APP", "AWKEY", required=True),
    SLTField("/1LT/CF_E_EXT_IT", "DOC_LINE_NO", "Document line number", "CFIN_ACCIT_APP", "DOCLN", required=True),
    SLTField("/1LT/CF_E_EXT_IT", "EXTENSION_KEY", "Extension key", "CFIN_ACCIT_APP", "_KEY", required=True),
]


# Aggregate registry — indexed by SLT table name.
SLT_TARGETS: Dict[str, List[SLTField]] = {
    "/1LT/CF_E_HEADER": CF_E_HEADER,
    "/1LT/CF_E_ACCT": CF_E_ACCT,
    "/1LT/CF_E_DEBIT": CF_E_DEBIT,
    "/1LT/CF_E_CREDIT": CF_E_CREDIT,
    "/1LT/CF_E_PRDTAX": CF_E_PRDTAX,
    "/1LT/CF_E_WHTAX": CF_E_WHTAX,
    "/1LT/CF_E_COPA": CF_E_COPA,
    "/1LT/CF_E_CLRITM": CF_E_CLRITM,
    "/1LT/CF_E_CLRWHT": CF_E_CLRWHT,
    "/1LT/CF_E_DOCCHG": CF_E_DOCCHG,
    "/1LT/CF_E_EXTCHG": CF_E_EXTCHG,
    "/1LT/CF_E_EXTENT": CF_E_EXTENT,
    "/1LT/CF_E_EXT_IT": CF_E_EXT_IT,
}


# Which staging tables are relevant for which module's replication view.
MODULE_TARGETS: Dict[str, List[str]] = {
    "AP":  ["/1LT/CF_E_HEADER", "/1LT/CF_E_ACCT", "/1LT/CF_E_CREDIT",
            "/1LT/CF_E_PRDTAX", "/1LT/CF_E_WHTAX", "/1LT/CF_E_CLRITM",
            "/1LT/CF_E_CLRWHT", "/1LT/CF_E_DOCCHG"],
    "AR":  ["/1LT/CF_E_HEADER", "/1LT/CF_E_ACCT", "/1LT/CF_E_DEBIT",
            "/1LT/CF_E_PRDTAX", "/1LT/CF_E_CLRITM", "/1LT/CF_E_DOCCHG"],
    "GL":  ["/1LT/CF_E_HEADER", "/1LT/CF_E_ACCT", "/1LT/CF_E_COPA",
            "/1LT/CF_E_DOCCHG"],
}


def get_targets_for_module(module: str) -> Dict[str, List[SLTField]]:
    """Return the subset of staging tables (and their fields) relevant to a module."""
    module = module.upper()
    if module not in MODULE_TARGETS:
        raise ValueError(f"Unknown module: {module!r}. Valid: {list(MODULE_TARGETS)}")
    return {table: SLT_TARGETS[table] for table in MODULE_TARGETS[module]}


def get_table_definitions(slt_table: str) -> List[SLTField]:
    """Return the field list for a single staging table."""
    if slt_table not in SLT_TARGETS:
        raise ValueError(f"Unknown SLT table: {slt_table!r}")
    return SLT_TARGETS[slt_table]


def total_field_count() -> int:
    return sum(len(fields) for fields in SLT_TARGETS.values())
