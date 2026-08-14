"""Authoritative reference data for ERPForge."""

from .slt_targets import SLT_TARGETS, get_targets_for_module, get_table_definitions
from .view_column_schemas import VIEW_COLUMN_SCHEMAS, get_column_schema
from .line_type_routing import LINE_TYPE_ROUTING, get_target_table_for_line_type
from .d365_relationships import D365_RELATIONSHIPS

__all__ = [
    "SLT_TARGETS",
    "get_targets_for_module",
    "get_table_definitions",
    "VIEW_COLUMN_SCHEMAS",
    "get_column_schema",
    "LINE_TYPE_ROUTING",
    "get_target_table_for_line_type",
    "D365_RELATIONSHIPS",
]
