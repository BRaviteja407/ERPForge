"""
Base Agent class.

All ERPForge agents share a uniform interface. The agents are intentionally
thin wrappers around the corresponding pipeline modules — the SPEC's
architecture treats the modules as the units of work, and the agent layer
exists so the Coordinator can orchestrate, observe, and retry them through
a consistent ``run() -> AgentResult`` contract.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class AgentResult:
    name: str
    success: bool
    payload: Any = None
    error: Optional[str] = None
    notes: List[str] = field(default_factory=list)
    metrics: Dict[str, Any] = field(default_factory=dict)


class Agent(ABC):
    name: str = "agent"

    @abstractmethod
    def run(self, **kwargs) -> AgentResult: ...
