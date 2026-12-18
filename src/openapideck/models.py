"""Core typed models for OpenAPIDeck."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Severity(str, Enum):
    """Severity level for contract diff and hygiene findings."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

    @property
    def rank(self) -> int:
        ranks = {
            Severity.CRITICAL: 4,
            Severity.HIGH: 3,
            Severity.MEDIUM: 2,
            Severity.LOW: 1,
        }
        return ranks[self]


@dataclass(frozen=True)
class ContractFinding:
    """A single contract breaking-change or spec hygiene finding."""

    rule_id: str
    severity: Severity
    breaking: bool
    method: str
    path: str
    location: str
    message: str
    remediation: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity.value,
            "breaking": self.breaking,
            "method": self.method,
            "path": self.path,
            "location": self.location,
            "message": self.message,
            "remediation": self.remediation,
        }


@dataclass
class DiffReport:
    """Summary and detailed findings of comparing two OpenAPI contracts or linting one."""

    old_title: str
    old_version: str
    new_title: str
    new_version: str
    findings: list[ContractFinding] = field(default_factory=list)
    added_operations: list[str] = field(default_factory=list)
    removed_operations: list[str] = field(default_factory=list)
    total_operations: int = 0

    @property
    def breaking_count(self) -> int:
        return sum(1 for item in self.findings if item.breaking)

    @property
    def hygiene_count(self) -> int:
        return sum(1 for item in self.findings if not item.breaking)

    @property
    def score(self) -> int:
        penalties = {
            Severity.CRITICAL: 25,
            Severity.HIGH: 15,
            Severity.MEDIUM: 8,
            Severity.LOW: 3,
        }
        deduction = sum(penalties[f.severity] for f in self.findings)
        return max(0, 100 - deduction)

    @property
    def grade(self) -> str:
        s = self.score
        if s == 100:
            return "A+"
        if s >= 90:
            return "A"
        if s >= 80:
            return "B"
        if s >= 65:
            return "C"
        if s >= 50:
            return "D"
        return "F"

    @property
    def recommended_bump(self) -> str:
        if self.breaking_count > 0:
            return "MAJOR"
        if self.added_operations:
            return "MINOR"
        return "PATCH"

    def should_fail(self, fail_on: Severity | None) -> bool:
        if fail_on is None:
            return False
        return any(f.severity.rank >= fail_on.rank for f in self.findings)

    def to_dict(self) -> dict[str, Any]:
        return {
            "old_spec": {"title": self.old_title, "version": self.old_version},
            "new_spec": {"title": self.new_title, "version": self.new_version},
            "score": self.score,
            "grade": self.grade,
            "recommended_bump": self.recommended_bump,
            "total_operations": self.total_operations,
            "breaking_count": self.breaking_count,
            "hygiene_count": self.hygiene_count,
            "added_operations": list(self.added_operations),
            "removed_operations": list(self.removed_operations),
            "findings": [f.to_dict() for f in self.findings],
        }


@dataclass(frozen=True)
class OperationInfo:
    """Normalized representation of an OpenAPI path + HTTP method operation."""

    method: str
    path: str
    operation_id: str
    summary: str
    description: str
    tags: tuple[str, ...]
    parameters: tuple[dict[str, Any], ...]
    request_body: dict[str, Any] | None
    request_schema: dict[str, Any] | None
    request_required: bool
    responses: dict[str, dict[str, Any]]
    security: tuple[dict[str, list[str]], ...]
    deprecated: bool = False


@dataclass(frozen=True)
class ValidationIssue:
    """Schema validation diagnostic produced by the stateful mock engine."""

    location: str
    rule: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "location": self.location,
            "rule": self.rule,
            "message": self.message,
        }


@dataclass
class MockResponse:
    """HTTP response envelope returned by MockDeckEngine."""

    status: int
    body: Any
    headers: dict[str, str] = field(default_factory=dict)
    operation_id: str | None = None
    validation_issues: list[ValidationIssue] = field(default_factory=list)
    chaos_injected: bool = False


@dataclass
class RequestLogEntry:
    """Recorded request/response event for Studio Flight-Deck observability."""

    id: int
    timestamp: str
    method: str
    path: str
    status: int
    operation_id: str
    latency_ms: float
    validation_issues: int
    chaos_injected: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "timestamp": self.timestamp,
            "method": self.method,
            "path": self.path,
            "status": self.status,
            "operation_id": self.operation_id,
            "latency_ms": round(self.latency_ms, 2),
            "validation_issues": self.validation_issues,
            "chaos_injected": self.chaos_injected,
        }
