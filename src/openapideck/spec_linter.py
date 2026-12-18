"""OpenAPI 3.0 / 3.1 hygiene and AI-agent safety linter (rules OAS006-OAS008)."""

from __future__ import annotations

from typing import Any

from openapideck.models import ContractFinding, DiffReport, Severity
from openapideck.spec_loader import (
    HTTP_METHODS,
    extract_json_media_schema,
    extract_operations,
    load_spec,
)

FIXED_STRING_FORMATS: frozenset[str] = frozenset({"uuid", "date", "date-time", "byte"})


def _schema_types(schema: dict[str, Any]) -> set[str]:
    raw_type = schema.get("type")
    if isinstance(raw_type, str):
        return {raw_type}
    if isinstance(raw_type, list):
        return {str(t) for t in raw_type if isinstance(t, str)}
    if "properties" in schema:
        return {"object"}
    if "items" in schema:
        return {"array"}
    return set()


def _check_unconstrained_input_schema(
    schema: dict[str, Any],
    *,
    method: str,
    path: str,
    location: str,
    findings: list[ContractFinding],
    depth: int = 0,
) -> None:
    if depth > 8 or "$circular_ref" in schema:
        return

    types = _schema_types(schema)
    if (
        "string" in types
        and "maxLength" not in schema
        and "enum" not in schema
        and "const" not in schema
        and str(schema.get("format", "")) not in FIXED_STRING_FORMATS
    ):
        findings.append(
            ContractFinding(
                rule_id="OAS007",
                severity=Severity.MEDIUM,
                breaking=False,
                method=method,
                path=path,
                location=location,
                message=f"Unconstrained string input at `{location}` lacks `maxLength` or `enum`.",
                remediation="Add `maxLength` (or `enum`) to bound payload size and prevent agent prompt/payload amplification.",
            )
        )

    if "array" in types:
        if "maxItems" not in schema:
            findings.append(
                ContractFinding(
                    rule_id="OAS007",
                    severity=Severity.MEDIUM,
                    breaking=False,
                    method=method,
                    path=path,
                    location=location,
                    message=f"Unconstrained array input at `{location}` lacks `maxItems`.",
                    remediation="Add `maxItems` to bound batch array inputs for API and AI tool safety.",
                )
            )
        items = schema.get("items")
        if isinstance(items, dict):
            _check_unconstrained_input_schema(
                items,
                method=method,
                path=path,
                location=f"{location}[]",
                findings=findings,
                depth=depth + 1,
            )

    if "object" in types:
        props = schema.get("properties")
        if isinstance(props, dict):
            for prop_name, prop_schema in props.items():
                if isinstance(prop_schema, dict):
                    _check_unconstrained_input_schema(
                        prop_schema,
                        method=method,
                        path=path,
                        location=f"{location}.{prop_name}",
                        findings=findings,
                        depth=depth + 1,
                    )


def audit_spec_hygiene(
    spec: dict[str, Any],
    *,
    ignore_rules: set[str] | None = None,
) -> list[ContractFinding]:
    """Run OAS006, OAS007, and OAS008 spec hygiene & agent-safety checks on a resolved spec."""
    ignored = {r.upper() for r in (ignore_rules or set())}
    findings: list[ContractFinding] = []

    paths = spec.get("paths")
    seen_op_ids: dict[str, str] = {}
    if isinstance(paths, dict) and "OAS006" not in ignored:
        for path_key, path_item in paths.items():
            if not isinstance(path_item, dict):
                continue
            for method in HTTP_METHODS:
                raw_op = path_item.get(method)
                if not isinstance(raw_op, dict):
                    continue
                op_id = raw_op.get("operationId")
                method_up = method.upper()
                if not isinstance(op_id, str) or not op_id.strip():
                    findings.append(
                        ContractFinding(
                            rule_id="OAS006",
                            severity=Severity.LOW,
                            breaking=False,
                            method=method_up,
                            path=str(path_key),
                            location=f"paths.{path_key}.{method}.operationId",
                            message=f"Operation `{method_up} {path_key}` is missing an explicit `operationId`.",
                            remediation="Define a stable `operationId` so SDK generators and MCP tools expose deterministic identifiers.",
                        )
                    )
                else:
                    clean_id = op_id.strip()
                    prev = seen_op_ids.get(clean_id)
                    if prev is not None:
                        findings.append(
                            ContractFinding(
                                rule_id="OAS006",
                                severity=Severity.LOW,
                                breaking=False,
                                method=method_up,
                                path=str(path_key),
                                location=f"paths.{path_key}.{method}.operationId",
                                message=f"Duplicate `operationId` `{clean_id}` (already used by `{prev}`).",
                                remediation="Ensure every operation has a unique `operationId` across the OpenAPI document.",
                            )
                        )
                    else:
                        seen_op_ids[clean_id] = f"{method_up} {path_key}"

    operations = extract_operations(spec)
    for op in operations:
        # OAS007: Unconstrained string/array inputs
        if "OAS007" not in ignored:
            for param in op.parameters:
                p_name = str(param.get("name", "param"))
                p_in = str(param.get("in", "query"))
                p_schema = param.get("schema")
                if isinstance(p_schema, dict):
                    _check_unconstrained_input_schema(
                        p_schema,
                        method=op.method,
                        path=op.path,
                        location=f"{p_in}.{p_name}",
                        findings=findings,
                    )
            if op.request_schema is not None:
                _check_unconstrained_input_schema(
                    op.request_schema,
                    method=op.method,
                    path=op.path,
                    location="requestBody",
                    findings=findings,
                )

        # OAS008: Undocumented error schemas
        if "OAS008" not in ignored:
            has_error_schema = False
            for status_code, resp_obj in op.responses.items():
                is_err = status_code == "default" or (
                    len(status_code) == 3 and status_code[0] in ("4", "5")
                )
                if is_err and extract_json_media_schema(resp_obj.get("content")) is not None:
                    has_error_schema = True
                    break
            if not has_error_schema:
                findings.append(
                    ContractFinding(
                        rule_id="OAS008",
                        severity=Severity.LOW,
                        breaking=False,
                        method=op.method,
                        path=op.path,
                        location=f"paths.{op.path}.{op.method.lower()}.responses",
                        message=f"Operation `{op.method} {op.path}` has no structured `4xx`/`5xx`/`default` JSON error schema.",
                        remediation="Document at least one `4xx`/`5xx` or `default` error response schema so clients and agents parse failures reliably.",
                    )
                )

    return findings


def lint_spec(
    source: Any,
    *,
    ignore_rules: set[str] | None = None,
) -> DiffReport:
    """Load and lint a single OpenAPI specification, returning a `DiffReport` scorecard."""
    spec = load_spec(source, resolve_refs=True)
    raw_info = spec.get("info")
    info: dict[str, Any] = raw_info if isinstance(raw_info, dict) else {}
    title = str(info.get("title", "Untitled API"))
    version = str(info.get("version", "0.0.0"))
    ops = extract_operations(spec)
    findings = audit_spec_hygiene(spec, ignore_rules=ignore_rules)
    return DiffReport(
        old_title=title,
        old_version=version,
        new_title=title,
        new_version=version,
        findings=findings,
        total_operations=len(ops),
    )
