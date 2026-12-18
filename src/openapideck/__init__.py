"""OpenAPIDeck — Zero-dependency OpenAPI 3.0 / 3.1 Flight-Deck."""

from __future__ import annotations

from openapideck.contract_diff import diff_specs
from openapideck.demo_specs import get_demo_spec_v1, get_demo_spec_v2
from openapideck.mcp_server import OpenAPIDeckMCPServer
from openapideck.mock_engine import MockDeckEngine, synthesize_from_schema
from openapideck.models import (
    ContractFinding,
    DiffReport,
    MockResponse,
    OperationInfo,
    Severity,
    ValidationIssue,
)
from openapideck.spec_linter import lint_spec
from openapideck.spec_loader import SpecLoadError, extract_operations, load_spec, resolve_spec

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "ContractFinding",
    "DiffReport",
    "MockDeckEngine",
    "MockResponse",
    "OpenAPIDeckMCPServer",
    "OperationInfo",
    "Severity",
    "SpecLoadError",
    "ValidationIssue",
    "diff_specs",
    "extract_operations",
    "get_demo_spec_v1",
    "get_demo_spec_v2",
    "lint_spec",
    "load_spec",
    "resolve_spec",
    "synthesize_from_schema",
]
