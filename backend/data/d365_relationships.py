"""
Authoritative D365 F&O table relationships sourced from:
  - AX2012 ERD: https://alexdmeyer.com/ax2012erd/
  - F&O has same core schema for financial tables

These are NAMED COLUMN relationships, not RecId guesses.
Format: (parent_table, parent_column, child_table, child_column, description)

RecId relationships are only included where the child table's FK column
has a SPECIFIC non-generic name (e.g. PaymCalendar, not just RecId).
"""

D365_RELATIONSHIPS = [
    # ── ACCOUNTS PAYABLE ──────────────────────────────────────────────────
    # VendTable is the vendor master — VendTrans references it by AccountNum
    ("VendTable",        "AccountNum",      "VendTrans",          "AccountNum",       "Vendor account → AP transactions"),
    ("VendTable",        "AccountNum",      "VendInvoiceJour",    "InvoiceAccount",   "Vendor account → invoice journal"),
    ("VendTable",        "AccountNum",      "VendInvoiceJour",    "OrderAccount",     "Vendor order account → invoice journal"),
    ("VendTable",        "AccountNum",      "VendInvoiceTrans",   "InvoiceAccount",   "Vendor account → invoice lines"),
    ("VendTable",        "AccountNum",      "VendTransOpen",      "AccountNum",       "Vendor account → open transactions"),
    ("VendInvoiceJour",  "InvoiceId",       "VendInvoiceTrans",   "InvoiceId",        "Invoice header → invoice lines"),
    ("VendInvoiceJour",  "PurchId",         "VendInvoiceTrans",   "PurchId",          "Purchase order → invoice lines"),
    ("VendTrans",        "Voucher",         "VendInvoiceJour",    "LedgerVoucher",    "AP transaction voucher → invoice journal"),
    ("VendTrans",        "AccountNum",      "VendTransOpen",      "AccountNum",       "AP transaction → open items"),
    ("VendTrans",        "RecId",           "VendTransMark",      "VendTrans",        "AP transaction → settlement marking"),
    # Payment terms
    ("PaymTerm",         "PaymTermId",      "VendTable",          "PaymTermId",       "Payment terms → vendor"),
    ("PaymTerm",         "PaymTermId",      "VendInvoiceJour",    "PaymTermId",       "Payment terms → invoice journal"),
    # Tax
    ("TaxGroupHeading",  "TaxGroup",        "VendTable",          "TaxGroup",         "Tax group → vendor"),
    ("TaxGroupHeading",  "TaxGroup",        "VendInvoiceJour",    "TaxGroup",         "Tax group → invoice"),

    # ── ACCOUNTS RECEIVABLE ───────────────────────────────────────────────
    ("CustTable",        "AccountNum",      "CustTrans",          "AccountNum",       "Customer account → AR transactions"),
    ("CustTable",        "AccountNum",      "CustInvoiceJour",    "InvoiceAccount",   "Customer account → invoice journal"),
    ("CustTable",        "AccountNum",      "CustInvoiceJour",    "OrderAccount",     "Customer order account → invoice journal"),
    ("CustTable",        "AccountNum",      "CustInvoiceTrans",   "InvoiceAccount",   "Customer account → invoice lines"),
    ("CustTable",        "AccountNum",      "CustTransOpen",      "AccountNum",       "Customer account → open transactions"),
    ("CustInvoiceJour",  "InvoiceId",       "CustInvoiceTrans",   "InvoiceId",        "Invoice header → invoice lines"),
    ("CustInvoiceTrans", "SalesId",         "CustInvoiceJour",    "SalesId",          "Sales order → invoice journal"),
    ("CustTrans",        "Voucher",         "CustInvoiceJour",    "LedgerVoucher",    "AR transaction voucher → invoice journal"),
    ("CustTrans",        "AccountNum",      "CustTransOpen",      "AccountNum",       "AR transaction → open items"),
    ("CustTrans",        "RecId",           "CustTransMark",      "CustTrans",        "AR transaction → settlement marking"),

    # ── GENERAL LEDGER ────────────────────────────────────────────────────
    ("GeneralJournalEntry",          "RecId",          "GeneralJournalAccountEntry", "GeneralJournalEntry",            "GJ header → GJ account lines"),
    ("GeneralJournalAccountEntry",   "LedgerAccount",  "DimensionAttributeValueCombination", "RecId",             "Ledger account dimension → dimension combination"),
    ("DimensionAttributeValueCombination", "RecId",    "MainAccount",                "RecId",                          "Dimension combination → main account"),
    ("MainAccount",                  "MainAccountId",  "GeneralJournalAccountEntry", "MainAccountId",                  "Chart of accounts → GJ lines"),
    ("LedgerJournalTable",           "JournalNum",     "LedgerJournalTrans",         "JournalNum",                     "Journal header → journal lines"),
    ("LedgerJournalTrans",           "Voucher",        "GeneralJournalEntry",         "SubledgerVoucher",               "Journal line voucher → GJ entry"),
    ("LedgerPeriod",                 "PeriodCode",     "GeneralJournalEntry",         "PeriodCode",                     "Fiscal period → GJ entries"),
    ("Ledger",                       "RecId",          "GeneralJournalEntry",          "Ledger",                         "Ledger definition → GJ entries"),

    # ── CROSS-MODULE (shared tables) ──────────────────────────────────────
    ("CompanyInfo",      "DataAreaId",      "VendTable",           "DataAreaId",      "Company → vendor (entity partition)"),
    ("CompanyInfo",      "DataAreaId",      "CustTable",           "DataAreaId",      "Company → customer (entity partition)"),
    ("CompanyInfo",      "DataAreaId",      "VendTrans",           "DataAreaId",      "Company → AP transactions"),
    ("CompanyInfo",      "DataAreaId",      "CustTrans",           "DataAreaId",      "Company → AR transactions"),
    ("CompanyInfo",      "DataAreaId",      "GeneralJournalEntry", "DataAreaId",      "Company → GL entries"),

    # ── WITHHOLDING TAX ───────────────────────────────────────────────────
    ("VendTrans",        "RecId",           "TaxWithholdTrans",    "SourceRecId",     "AP transaction → WHT lines"),
    ("CustTrans",        "RecId",           "TaxWithholdTrans",    "SourceRecId",     "AR transaction → WHT lines"),
]
