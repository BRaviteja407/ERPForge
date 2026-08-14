"""
Microsoft Dynamics 365 F&O source adapter.

Connects to a real SQL Server database via pyodbc and queries
INFORMATION_SCHEMA to enumerate the actual table set. Fuzzy resolution
from canonical D365 names (VENDTRANS, CUSTTABLE, ...) to whatever the
cloud-staging name is (ISW_VENDTRANS_STAGING, PRD_VENDTRANS_HIST, ...)
is delegated to utils.fuzzy_matcher.
"""

from __future__ import annotations

from typing import Dict, List, Optional

import pyodbc

from ..config import settings
from ..utils.fuzzy_matcher import resolve_canonical, filter_d365_tables
from ..utils.logger import get_logger
from .base_adapter import ColumnInfo, ERPAdapter, ForeignKeyInfo, TableInfo


log = get_logger("d365_adapter")


# Canonical table sets per module — what ERPForge asks for.
# The fuzzy matcher resolves each to the actual name in the live DB.
# Keyword patterns used to auto-discover module-relevant tables from the live DB.
# The ingester queries INFORMATION_SCHEMA.TABLES and keeps any table whose name
# contains at least one of these keywords (case-insensitive).
# No hardcoded table names — actual names come from your live D365 database.
# Exact canonical table names per module (after stripping env prefix/suffix).
# Using exact names avoids substring over-matching (e.g. LEDGER matching
# LEDGERJOURNALTABLE, LEDGERBALANCE, etc.)
_MODULE_TABLES: Dict[str, List[str]] = {
    "AP": [
        "VendTable",                          # Vendor master
        "VendTrans",                          # AP subledger transactions
        "VendInvoiceJour",                    # Invoice journal header
        "VendInvoiceTrans",                   # Invoice journal lines
        "VendTransOpen",                      # Open AP items
        "GeneralJournalEntry",               # GL voucher header
        "GeneralJournalAccountEntry",        # GL accounting lines
        "DimensionAttributeValueCombination", # Ledger dimension combos
        "MainAccount",                        # Chart of accounts
        "CompanyInfo",                        # Company / legal entity
    ],
    "AR": [
        "CustTable",                          # Customer master
        "CustTrans",                          # AR subledger transactions
        "CustInvoiceJour",                    # Invoice journal header
        "CustInvoiceTrans",                   # Invoice journal lines
        "CustTransOpen",                      # Open AR items
        "GeneralJournalEntry",
        "GeneralJournalAccountEntry",
        "DimensionAttributeValueCombination",
        "MainAccount",
        "CompanyInfo",
    ],
    "GL": [
        "GeneralJournalEntry",               # GL voucher header
        "GeneralJournalAccountEntry",        # GL accounting lines
        "DimensionAttributeValueCombination", # Ledger dimension combos
        "MainAccount",                        # Chart of accounts
        "CompanyInfo",                        # Company / legal entity
        "LedgerJournalTable",                # Journal header
        "LedgerJournalTrans",                # Journal lines
    ],
}

# Keep old name for backward compat — points to same dict
_MODULE_KEYWORDS = _MODULE_TABLES


class D365Adapter(ERPAdapter):
    erp_name = "D365FNO"

    def __init__(self, shared_connection=None) -> None:
        """
        If shared_connection is provided (from db.py singleton), reuse it.
        Otherwise fall back to opening a new connection.
        """
        self._alias_map = {}
        self._actual_tables_cache: Optional[List[str]] = None
        self._shared_conn = shared_connection  # injected shared connection
        self._connection: Optional[pyodbc.Connection] = None
        log.info("D365Adapter initialised. Using %s / %s",
                 settings.db_server, settings.db_database)

    # ------------------------------------------------------------------
    # Connection management — reuse shared connection where possible
    # ------------------------------------------------------------------
    def _connect(self) -> pyodbc.Connection:
        # Prefer the shared singleton connection
        if self._shared_conn is not None:
            try:
                self._shared_conn.cursor().execute("SELECT 1")
                return self._shared_conn
            except Exception:
                log.warning("Shared connection stale — falling back to new connection.")
                self._shared_conn = None

        # Local connection fallback
        if self._connection is not None:
            try:
                self._connection.cursor().execute("SELECT 1")
                return self._connection
            except Exception:
                self._connection = None
        self._connection = pyodbc.connect(settings.odbc_connection_string, autocommit=True)
        log.info("Connected to SQL Server.")
        return self._connection

    def is_connected(self) -> bool:
        try:
            cursor = self._connect().cursor()
            cursor.execute("SELECT 1")
            cursor.fetchone()
            cursor.close()
            return True
        except Exception as exc:
            log.warning("D365 connectivity check failed: %s", exc)
            return False

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------
    def _all_actual_table_names(self) -> List[str]:
        if self._actual_tables_cache is not None:
            return self._actual_tables_cache
        cursor = self._connect().cursor()
        cursor.execute(
            "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES "
            "WHERE TABLE_TYPE = 'BASE TABLE'"
        )
        self._actual_tables_cache = sorted(row[0] for row in cursor.fetchall())
        cursor.close()
        log.info("Discovered %d tables in source database.", len(self._actual_tables_cache))
        return self._actual_tables_cache

    def _resolve(self, canonical: str) -> Optional[str]:
        result = resolve_canonical(
            canonical=canonical,
            actual_tables=self._all_actual_table_names(),
        )
        if result is None:
            log.warning("Could not resolve canonical table %s.", canonical)
            return None
        log.debug("Resolved %s -> %s", canonical, result)
        return result

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def list_tables(self, module: Optional[str] = None) -> List[str]:
        """
        Return tables relevant to the given module by scanning the live DB
        and keeping any table whose name contains one of the module keywords.
        Falls back to returning all discovered tables if module is None.
        """
        all_tables = self._all_actual_table_names()

        if module is None:
            return sorted(all_tables)

        module = module.upper()
        if module not in _MODULE_KEYWORDS:
            raise ValueError(f"Unknown module: {module!r}. Valid: {list(_MODULE_KEYWORDS)}")

        # Exact canonical names — fuzzy-match each against actual DB table names
        canonical_names = _MODULE_TABLES.get(module, [])
        matched = []
        seen = set()
        for canonical in canonical_names:
            actual = resolve_canonical(canonical, all_tables)
            if actual and actual not in seen:
                matched.append(actual)
                seen.add(actual)
            elif not actual:
                log.debug("Table %s not found in DB (module %s) — skipping.", canonical, module)

        log.info("Module %s: matched %d tables from %d total in DB.",
                 module, len(matched), len(all_tables))
        return matched

    def list_all_tables(self) -> list:
        """Return every base-table name from the live database with no module filter."""
        return list(self._all_actual_table_names())

    def get_table(self, canonical_name: str) -> TableInfo:
        canonical = canonical_name.upper()
        actual = self._resolve(canonical)
        if actual is None:
            raise ValueError(f"Table {canonical!r} not found in source schema.")
        return self._build_table_info(canonical, actual)

    def get_tables(self, canonical_names: List[str]) -> Dict[str, TableInfo]:
        out: Dict[str, TableInfo] = {}
        for canonical in canonical_names:
            try:
                out[canonical.upper()] = self.get_table(canonical)
            except ValueError as exc:
                log.warning("Skipping %s: %s", canonical, exc)
        return out

    # ------------------------------------------------------------------
    # Table-info construction from live DB
    # ------------------------------------------------------------------
    def _build_table_info(self, canonical: str, actual: str) -> TableInfo:
        conn = self._connect()
        cursor = conn.cursor()

        # columns
        cursor.execute(
            """
            SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE,
                   CHARACTER_MAXIMUM_LENGTH, NUMERIC_PRECISION, NUMERIC_SCALE
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_NAME = ?
            ORDER BY ORDINAL_POSITION
            """,
            actual,
        )
        columns: List[ColumnInfo] = []
        for col_name, data_type, is_nullable, char_len, num_prec, num_scale in cursor.fetchall():
            full_type = data_type.upper()
            if char_len and char_len > 0:
                full_type = f"{full_type}({char_len})"
            elif num_prec is not None:
                full_type = f"{full_type}({num_prec},{num_scale or 0})"
            columns.append(ColumnInfo(
                name=col_name,
                data_type=full_type,
                nullable=(is_nullable == "YES"),
            ))

        # primary key
        cursor.execute(
            """
            SELECT kcu.COLUMN_NAME
            FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS tc
            JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE kcu
              ON tc.CONSTRAINT_NAME = kcu.CONSTRAINT_NAME
            WHERE tc.TABLE_NAME = ? AND tc.CONSTRAINT_TYPE = 'PRIMARY KEY'
            ORDER BY kcu.ORDINAL_POSITION
            """,
            actual,
        )
        primary_key = [row[0] for row in cursor.fetchall()]

        # foreign keys
        cursor.execute(
            """
            SELECT
                kcu.COLUMN_NAME,
                ccu.TABLE_NAME  AS referenced_table,
                ccu.COLUMN_NAME AS referenced_column
            FROM INFORMATION_SCHEMA.REFERENTIAL_CONSTRAINTS rc
            JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE kcu
              ON rc.CONSTRAINT_NAME = kcu.CONSTRAINT_NAME
            JOIN INFORMATION_SCHEMA.CONSTRAINT_COLUMN_USAGE ccu
              ON rc.UNIQUE_CONSTRAINT_NAME = ccu.CONSTRAINT_NAME
            WHERE kcu.TABLE_NAME = ?
            """,
            actual,
        )
        foreign_keys = [
            ForeignKeyInfo(column=col, referenced_table=ref_tbl, referenced_column=ref_col)
            for col, ref_tbl, ref_col in cursor.fetchall()
        ]
        cursor.close()

        return TableInfo(
            canonical_name=canonical,
            actual_name=actual,
            primary_key=primary_key,
            columns=columns,
            foreign_keys=foreign_keys,
        )
