"""LangChain agent wrappers per SPEC Section 8 Module 6.

Each agent wraps one underlying ERPForge module and exposes a single
public ``run()`` method the Coordinator can call.
"""

from .base import Agent, AgentResult
from .schema_discovery_agent import SchemaDiscoveryAgent
from .structure_reasoning_agent import StructureReasoningAgent
from .retrieval_agent import RetrievalAgent
from .generator_agent import GeneratorAgent
from .validator_agent import ValidatorAgent
from .mapping_agent import MappingAgent

__all__ = [
    "Agent",
    "AgentResult",
    "SchemaDiscoveryAgent",
    "StructureReasoningAgent",
    "RetrievalAgent",
    "GeneratorAgent",
    "ValidatorAgent",
    "MappingAgent",
]
