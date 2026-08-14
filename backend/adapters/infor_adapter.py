"""
Infor LN adapter stub.

Same shape as the Oracle stub — present so that the SchemaIngester factory
has a clear extension point. Implementation is deferred.
"""

from typing import Dict, List, Optional

from .base_adapter import ERPAdapter, TableInfo


class InforAdapter(ERPAdapter):
    erp_name = "INFOR_LN"

    def list_tables(self, module: Optional[str] = None) -> List[str]:
        raise NotImplementedError(
            "Infor LN adapter is not yet implemented. "
            "Extend InforAdapter to support this source."
        )

    def get_table(self, canonical_name: str) -> TableInfo:
        raise NotImplementedError("Infor LN adapter is not yet implemented.")

    def get_tables(self, canonical_names: List[str]) -> Dict[str, TableInfo]:
        raise NotImplementedError("Infor LN adapter is not yet implemented.")

    def is_connected(self) -> bool:
        return False
