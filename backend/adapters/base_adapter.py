"""
Abstract base class for source-ERP adapters.

ERPForge speaks to source ERPs through this interface. Today only the D365
adapter is functional; Oracle EBS and Infor are stubs that raise
``NotImplementedError`` so future contributors have an obvious extension
point per the SPEC's extensibility goal.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Dict, List, Optional


@dataclass(frozen=True)
class ColumnInfo:
    name: str
    data_type: str
    nullable: bool


@dataclass(frozen=True)
class ForeignKeyInfo:
    column: str
    referenced_table: str
    referenced_column: str


@dataclass(frozen=True)
class TableInfo:
    canonical_name: str         # what ERPForge calls it internally, e.g. "VENDTRANS"
    actual_name: str            # what it is actually called in the database
    primary_key: List[str]
    columns: List[ColumnInfo]
    foreign_keys: List[ForeignKeyInfo]


class ERPAdapter(ABC):
    """
    The contract every source-ERP adapter must satisfy.

    The Schema Ingester only knows about this interface, which lets us swap
    in different ERPs without touching the downstream pipeline.
    """

    erp_name: str = "unknown"

    @abstractmethod
    def list_tables(self, module: Optional[str] = None) -> List[str]:
        """Return canonical table names available to the given module (or all)."""

    @abstractmethod
    def get_table(self, canonical_name: str) -> TableInfo:
        """Return full structural metadata for a single table."""

    @abstractmethod
    def get_tables(self, canonical_names: List[str]) -> Dict[str, TableInfo]:
        """Fetch multiple tables in one batch."""

    def is_connected(self) -> bool:
        """Best-effort liveness check. Adapters may override."""
        return True
