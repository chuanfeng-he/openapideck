"""OpenAPI 3.0 / 3.1 Breaking-Change Contract Diff Auditor (OAS001-OAS008)."""

from __future__ import annotations

from typing import Any

from openapideck.models import ContractFinding, DiffReport, OperationInfo, Severity
from openapideck.spec_linter import audit_spec_hygiene
from openapideck.spec_loader import (
    extract_json_media_schema,
    extract_operations,
    load_spec,
)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _normalize_types(schema: dict[str, Any]) -> tuple[set[str], bool]:
    """Return `(non_null_types, is_nullable)` across OpenAPI 3.0 and 3.1 JSON Schemas."""
    nullable = bool(schema.get("nullable", False))
    raw_type = schema.get("type")
    types: set[str] = set()
    if isinstance(raw_type, str):
        if raw_type == "null":
            nullable = True
        else:
            types.add(raw_type)
    elif isinstance(raw_type, list):
        for item in raw_type:
            if item == "null":
                nullable = True
            elif isinstance(item, str):
                types.add(item)
    elif "properties" in schema:
        types.add("object")
    elif "items" in schema:
        types.add("array")

    for combiner in ("anyOf", "oneOf"):
        variants = schema.get(combiner)
        if isinstance(variants, list):
            for variant in variants:
                if isinstance(variant, dict):
                    v_types, v_null = _normalize_types(variant)
                    types |= v_types
                    nullable = nullable or v_null

    return types, nullable


def _is_request_type_compatible(old_types: set[str], new_types: set[str]) -> bool:
    if not old_types or not new_types:
        return True
    # New request schema must accept every type previously accepted.
    # Special case: integer is accepted by number.
    for old_t in old_types:
        if old_t in new_types:
            continue
        if old_t == "integer" and "number" in new_types:
            continue
        return False
    return True


def _is_response_type_compatible(old_types: set[str], new_types: set[str]) -> bool:
    if not old_types or not new_types:
        return True
    # Response must not emit types outside what old clients expect.
    for new_t in new_types:
        if new_t in old_types:
            continue
        if new_t == "integer" and "number" in old_types:
            continue
        return False
    return True


def _diff_request_schema(
    old_schema: dict[str, Any],
    new_schema: dict[str, Any],
    *,
    method: str,
    path: str,
    location: str,
    findings: list[ContractFinding],
    ignored: set[str],
    depth: int = 0,
) -> None:
    if depth > 8 or "$circular_ref" in old_schema or "$circular_ref" in new_schema:
        return

    old_types, old_null = _normalize_types(old_schema)
    new_types, new_null = _normalize_types(new_schema)

    if "OAS003" not in ignored:
        if not _is_request_type_compatible(old_types, new_types):
            findings.append(
                ContractFinding(
                    rule_id="OAS003",
                    severity=Severity.HIGH,
                    breaking=True,
                    method=method,
                    path=path,
                    location=location,
                    message=(
                        f"Incompatible request type change at `{location}`: "
                        f"`{sorted(old_types)}` -> `{sorted(new_types)}`."
                    ),
                    remediation="Keep the existing request field type or introduce a versioned endpoint / optional alias field.",
                )
            )
        elif old_null and not new_null:
            findings.append(
                ContractFinding(
                    rule_id="OAS003",
                    severity=Severity.HIGH,
                    breaking=True,
                    method=method,
                    path=path,
                    location=location,
                    message=f"Request input `{location}` previously allowed `null` and is now non-nullable.",
                    remediation="Continue accepting `null` on this request field to preserve backwards compatibility.",
                )
            )

        old_enum = old_schema.get("enum")
        new_enum = new_schema.get("enum")
        if isinstance(old_enum, list) and isinstance(new_enum, list):
            removed_vals = [v for v in old_enum if v not in new_enum]
            if removed_vals:
                findings.append(
                    ContractFinding(
                        rule_id="OAS003",
                        severity=Severity.HIGH,
                        breaking=True,
                        method=method,
                        path=path,
                        location=location,
                        message=(
                            f"Request enum narrowed at `{location}`; removed accepted values: {removed_vals!r}."
                        ),
                        remediation="Retain existing request enum values and deprecate legacy options gradually.",
                    )
                )
        elif not isinstance(old_enum, list) and isinstance(new_enum, list):
            findings.append(
                ContractFinding(
                    rule_id="OAS003",
                    severity=Severity.HIGH,
                    breaking=True,
                    method=method,
                    path=path,
                    location=location,
                    message=f"Previously unconstrained request input `{location}` is now restricted to enum {new_enum!r}.",
                    remediation="Avoid adding strict enum restrictions to existing request inputs without a major version bump.",
                )
            )

    # Object properties & newly required fields (OAS002)
    old_props = _as_dict(old_schema.get("properties"))
    new_props = _as_dict(new_schema.get("properties"))
    old_req = (
        {str(r) for r in old_schema.get("required", [])}
        if isinstance(old_schema.get("required"), list)
        else set()
    )
    new_req = (
        {str(r) for r in new_schema.get("required", [])}
        if isinstance(new_schema.get("required"), list)
        else set()
    )

    if "OAS002" not in ignored:
        for req_prop in sorted(new_req - old_req):
            findings.append(
                ContractFinding(
                    rule_id="OAS002",
                    severity=Severity.CRITICAL,
                    breaking=True,
                    method=method,
                    path=path,
                    location=f"{location}.{req_prop}",
                    message=f"Newly required request property `{req_prop}` added at `{location}.{req_prop}`.",
                    remediation="Make new request properties optional with a sensible server-side default.",
                )
            )

    for prop_name, old_prop_schema in old_props.items():
        new_prop_schema = new_props.get(prop_name)
        if isinstance(old_prop_schema, dict) and isinstance(new_prop_schema, dict):
            _diff_request_schema(
                old_prop_schema,
                new_prop_schema,
                method=method,
                path=path,
                location=f"{location}.{prop_name}",
                findings=findings,
                ignored=ignored,
                depth=depth + 1,
            )

    old_items = old_schema.get("items")
    new_items = new_schema.get("items")
    if isinstance(old_items, dict) and isinstance(new_items, dict):
        _diff_request_schema(
            old_items,
            new_items,
            method=method,
            path=path,
            location=f"{location}[]",
            findings=findings,
            ignored=ignored,
            depth=depth + 1,
        )


def _diff_response_schema(
    old_schema: dict[str, Any],
    new_schema: dict[str, Any],
    *,
    method: str,
    path: str,
    location: str,
    findings: list[ContractFinding],
    ignored: set[str],
    depth: int = 0,
) -> None:
    if depth > 8 or "$circular_ref" in old_schema or "$circular_ref" in new_schema:
        return

    old_types, old_null = _normalize_types(old_schema)
    new_types, new_null = _normalize_types(new_schema)

    if "OAS003" not in ignored:
        if not _is_response_type_compatible(old_types, new_types):
            findings.append(
                ContractFinding(
                    rule_id="OAS003",
                    severity=Severity.HIGH,
                    breaking=True,
                    method=method,
                    path=path,
                    location=location,
                    message=(
                        f"Incompatible response field type change at `{location}`: "
                        f"`{sorted(old_types)}` -> `{sorted(new_types)}`."
                    ),
                    remediation="Preserve documented response field types or add a new typed field alongside the legacy field.",
                )
            )
        elif not old_null and new_null:
            findings.append(
                ContractFinding(
                    rule_id="OAS003",
                    severity=Severity.HIGH,
                    breaking=True,
                    method=method,
                    path=path,
                    location=location,
                    message=f"Response field `{location}` widened from non-nullable to nullable.",
                    remediation="Keep existing non-null response guarantees so typed deserializers do not fail on `null`.",
                )
            )

    old_props = _as_dict(old_schema.get("properties"))
    new_props = _as_dict(new_schema.get("properties"))
    old_req = (
        {str(r) for r in old_schema.get("required", [])}
        if isinstance(old_schema.get("required"), list)
        else set()
    )
    new_req = (
        {str(r) for r in new_schema.get("required", [])}
        if isinstance(new_schema.get("required"), list)
        else set()
    )

    for prop_name, old_prop_schema in old_props.items():
        if prop_name not in new_props:
            if "OAS004" not in ignored:
                findings.append(
                    ContractFinding(
                        rule_id="OAS004",
                        severity=Severity.HIGH,
                        breaking=True,
                        method=method,
                        path=path,
                        location=f"{location}.{prop_name}",
                        message=f"Removed documented 2xx response property `{prop_name}` at `{location}.{prop_name}`.",
                        remediation="Keep returning the field (marked `deprecated: true` if needed) until the next major API version.",
                    )
                )
            continue

        if prop_name in old_req and prop_name not in new_req and "OAS004" not in ignored:
            findings.append(
                ContractFinding(
                    rule_id="OAS004",
                    severity=Severity.HIGH,
                    breaking=True,
                    method=method,
                    path=path,
                    location=f"{location}.{prop_name}",
                    message=f"Previously guaranteed (`required`) 2xx response property `{prop_name}` became optional.",
                    remediation="Continue populating `required` response fields unconditionally.",
                )
            )

        new_prop_schema = new_props.get(prop_name)
        if isinstance(old_prop_schema, dict) and isinstance(new_prop_schema, dict):
            _diff_response_schema(
                old_prop_schema,
                new_prop_schema,
                method=method,
                path=path,
                location=f"{location}.{prop_name}",
                findings=findings,
                ignored=ignored,
                depth=depth + 1,
            )

    old_items = old_schema.get("items")
    new_items = new_schema.get("items")
    if isinstance(old_items, dict) and isinstance(new_items, dict):
        _diff_response_schema(
            old_items,
            new_items,
            method=method,
            path=path,
            location=f"{location}[]",
            findings=findings,
            ignored=ignored,
            depth=depth + 1,
        )


def _diff_security(
    old_op: OperationInfo,
    new_op: OperationInfo,
    *,
    findings: list[ContractFinding],
    ignored: set[str],
) -> None:
    if "OAS005" in ignored:
        return

    old_public = len(old_op.security) == 0 or any(len(s) == 0 for s in old_op.security)
    new_public = len(new_op.security) == 0 or any(len(s) == 0 for s in new_op.security)

    if old_public and not new_public:
        schemes = sorted({k for entry in new_op.security for k in entry})
        findings.append(
            ContractFinding(
                rule_id="OAS005",
                severity=Severity.MEDIUM,
                breaking=True,
                method=new_op.method,
                path=new_op.path,
                location=f"paths.{new_op.path}.{new_op.method.lower()}.security",
                message=(
                    f"Authentication added to previously public endpoint `{new_op.method} {new_op.path}` "
                    f"(now requires {schemes!r})."
                ),
                remediation="Roll out mandatory authentication behind a new API version or transition window.",
            )
        )
        return

    if old_public or new_public:
        return

    # Check if every previously sufficient security requirement option still satisfies at least one new option
    def _satisfies(old_req: dict[str, list[str]], new_req: dict[str, list[str]]) -> bool:
        # Caller presenting `old_req` schemes+scopes satisfies `new_req` iff every scheme in `new_req`
        # is present in `old_req` and its required scopes are a subset of `old_req[scheme]`.
        for scheme_name, req_scopes in new_req.items():
            if scheme_name not in old_req:
                return False
            if not set(req_scopes).issubset(set(old_req[scheme_name])):
                return False
        return True

    for old_option in old_op.security:
        if not any(_satisfies(old_option, new_option) for new_option in new_op.security):
            findings.append(
                ContractFinding(
                    rule_id="OAS005",
                    severity=Severity.MEDIUM,
                    breaking=True,
                    method=new_op.method,
                    path=new_op.path,
                    location=f"paths.{new_op.path}.{new_op.method.lower()}.security",
                    message=(
                        f"Security scheme or required scopes tightened on `{new_op.method} {new_op.path}` "
                        f"(`{old_option}` no longer satisfies `{list(new_op.security)}`)."
                    ),
                    remediation="Accept legacy scopes/schemes alongside new scopes during migration.",
                )
            )
            break


def diff_specs(
    old_source: Any,
    new_source: Any,
    *,
    include_hygiene: bool = True,
    ignore_rules: set[str] | None = None,
) -> DiffReport:
    """Compare `old_source` and `new_source` OpenAPI specs for breaking changes (OAS001-OAS005) and hygiene (OAS006-OAS008)."""
    ignored = {r.upper() for r in (ignore_rules or set())}
    old_spec = load_spec(old_source, resolve_refs=True)
    new_spec = load_spec(new_source, resolve_refs=True)

    old_info = _as_dict(old_spec.get("info"))
    new_info = _as_dict(new_spec.get("info"))

    old_ops = {(op.method, op.path): op for op in extract_operations(old_spec)}
    new_ops = {(op.method, op.path): op for op in extract_operations(new_spec)}

    findings: list[ContractFinding] = []
    removed_operations: list[str] = []
    added_operations: list[str] = [
        f"{m} {p}" for (m, p) in new_ops if (m, p) not in old_ops
    ]

    new_paths_set = {p for (_, p) in new_ops}

    for (method, path), old_op in old_ops.items():
        if (method, path) not in new_ops:
            label = f"{method} {path}"
            removed_operations.append(label)
            if "OAS001" not in ignored:
                kind = "endpoint path" if path not in new_paths_set else "HTTP method"
                findings.append(
                    ContractFinding(
                        rule_id="OAS001",
                        severity=Severity.CRITICAL,
                        breaking=True,
                        method=method,
                        path=path,
                        location=f"paths.{path}.{method.lower()}",
                        message=f"Removed {kind}: `{method} {path}` (`{old_op.operation_id}`).",
                        remediation="Mark the operation `deprecated: true` instead of deleting it within the same major version.",
                    )
                )
            continue

        new_op = new_ops[(method, path)]

        # Compare parameters (OAS002 & OAS003)
        old_params = {
            (str(p.get("name", "")), str(p.get("in", ""))): p for p in old_op.parameters
        }
        new_params = {
            (str(p.get("name", "")), str(p.get("in", ""))): p for p in new_op.parameters
        }

        for (p_name, p_in), new_p in new_params.items():
            new_req = bool(new_p.get("required", False)) or p_in == "path"
            old_p = old_params.get((p_name, p_in))
            loc = f"{p_in}.{p_name}"
            if old_p is None:
                if new_req and "OAS002" not in ignored:
                    findings.append(
                        ContractFinding(
                            rule_id="OAS002",
                            severity=Severity.CRITICAL,
                            breaking=True,
                            method=method,
                            path=path,
                            location=loc,
                            message=f"Newly added required `{p_in}` parameter `{p_name}` on `{method} {path}`.",
                            remediation="Make newly added parameters optional (`required: false`) with a default value.",
                        )
                    )
            else:
                old_req = bool(old_p.get("required", False)) or p_in == "path"
                if not old_req and new_req and "OAS002" not in ignored:
                    findings.append(
                        ContractFinding(
                            rule_id="OAS002",
                            severity=Severity.CRITICAL,
                            breaking=True,
                            method=method,
                            path=path,
                            location=loc,
                            message=f"Optional `{p_in}` parameter `{p_name}` changed to `required: true`.",
                            remediation="Keep existing optional parameters optional to avoid breaking callers omitting them.",
                        )
                    )
                old_p_schema = old_p.get("schema")
                new_p_schema = new_p.get("schema")
                if isinstance(old_p_schema, dict) and isinstance(new_p_schema, dict):
                    _diff_request_schema(
                        old_p_schema,
                        new_p_schema,
                        method=method,
                        path=path,
                        location=loc,
                        findings=findings,
                        ignored=ignored,
                    )

        # Compare requestBody (OAS002 & OAS003)
        if not old_op.request_required and new_op.request_required and "OAS002" not in ignored:
            findings.append(
                ContractFinding(
                    rule_id="OAS002",
                    severity=Severity.CRITICAL,
                    breaking=True,
                    method=method,
                    path=path,
                    location="requestBody",
                    message=f"Request body on `{method} {path}` became mandatory (`required: true`).",
                    remediation="Allow empty or optional request bodies when previously optional.",
                )
            )
        if old_op.request_schema is not None and new_op.request_schema is not None:
            _diff_request_schema(
                old_op.request_schema,
                new_op.request_schema,
                method=method,
                path=path,
                location="requestBody",
                findings=findings,
                ignored=ignored,
            )

        # Compare 2xx success responses (OAS003 & OAS004)
        for status_code, old_resp in old_op.responses.items():
            if not status_code.startswith("2"):
                continue
            if status_code not in new_op.responses:
                if "OAS004" not in ignored:
                    findings.append(
                        ContractFinding(
                            rule_id="OAS004",
                            severity=Severity.HIGH,
                            breaking=True,
                            method=method,
                            path=path,
                            location=f"responses.{status_code}",
                            message=f"Removed documented `{status_code}` success response from `{method} {path}`.",
                            remediation="Preserve documented 2xx status codes expected by clients.",
                        )
                    )
                continue
            old_r_schema = extract_json_media_schema(old_resp.get("content"))
            new_r_schema = extract_json_media_schema(new_op.responses[status_code].get("content"))
            if old_r_schema is not None and new_r_schema is None:
                if "OAS004" not in ignored:
                    findings.append(
                        ContractFinding(
                            rule_id="OAS004",
                            severity=Severity.HIGH,
                            breaking=True,
                            method=method,
                            path=path,
                            location=f"responses.{status_code}",
                            message=f"Removed JSON response payload schema for `{status_code}` on `{method} {path}`.",
                            remediation="Keep returning the documented JSON payload for 2xx responses.",
                        )
                    )
            elif old_r_schema is not None and new_r_schema is not None:
                _diff_response_schema(
                    old_r_schema,
                    new_r_schema,
                    method=method,
                    path=path,
                    location=f"responses.{status_code}",
                    findings=findings,
                    ignored=ignored,
                )

        # Compare security requirements (OAS005)
        _diff_security(old_op, new_op, findings=findings, ignored=ignored)

    if include_hygiene:
        findings.extend(audit_spec_hygiene(new_spec, ignore_rules=ignored))

    return DiffReport(
        old_title=str(old_info.get("title", "Untitled API")),
        old_version=str(old_info.get("version", "0.0.0")),
        new_title=str(new_info.get("title", "Untitled API")),
        new_version=str(new_info.get("version", "0.0.0")),
        findings=findings,
        added_operations=added_operations,
        removed_operations=removed_operations,
        total_operations=len(new_ops),
    )
