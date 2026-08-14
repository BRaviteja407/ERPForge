"""Source-ERP adapters. D365 implemented; Oracle EBS and Infor are stubs."""

from .base_adapter import ERPAdapter, TableInfo, ColumnInfo, ForeignKeyInfo
from .d365_adapter import D365Adapter

__all__ = [
    "ERPAdapter",
    "TableInfo",
    "ColumnInfo",
    "ForeignKeyInfo",
    "D365Adapter",
]
