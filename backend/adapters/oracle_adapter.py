"""
Oracle E-Business Suite adapter stub.

Present so that the SchemaIngester factory has an obvious extension point.
Implementation is deferred to future work; today it raises NotImplementedError.
"""

from typing import Dict, List, Optional

from .base_adapter import ERPAdapter, TableInfo


class OracleEBSAdapter(ERPAdapter):
    erp_name = "ORACLE_EBS"

    def list_tables(self, module: Optional[str] = None) -> List[str]:
        raise NotImplementedError(
            "Oracle E-Business Suite adapter is not yet implemented. "
            "Extend OracleEBSAdapter to support this source."
        )

    def get_table(self, canonical_name: str) -> TableInfo:
        raise NotImplementedError("Oracle E-Business Suite adapter is not yet implemented.")

    def get_tables(self, canonical_names: List[str]) -> Dict[str, TableInfo]:
        raise NotImplementedError("Oracle E-Business Suite adapter is not yet implemented.")

    def is_connected(self) -> bool:
        return False
