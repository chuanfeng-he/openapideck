"""Stateful Schema-Aware Local Mock Server, Contract Validator, and Chaos Simulator."""

from __future__ import annotations

import copy
import json
import random
import re
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from openapideck.models import (
    MockResponse,
    OperationInfo,
    RequestLogEntry,
    ValidationIssue,
)
from openapideck.spec_loader import (
    extract_json_media_schema,
    extract_operations,
    load_spec,
)

_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _matches_schema_primitive(value: Any, expected: str) -> bool:
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return False


def _deterministic_uuid(seed: int) -> str:
    return f"00000000-0000-4000-8000-{max(1, seed):012d}"


def _primary_type(schema: dict[str, Any]) -> str:
    raw = schema.get("type")
    if isinstance(raw, str):
        return raw
    if isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, str) and entry != "null":
                return entry
        return "null"
    if "properties" in schema or "allOf" in schema:
        return "object"
    if "items" in schema:
        return "array"
    return "string"


def _allowed_types(schema: dict[str, Any]) -> tuple[set[str], bool]:
    nullable = bool(schema.get("nullable", False))
    raw = schema.get("type")
    out: set[str] = set()
    if isinstance(raw, str):
        if raw == "null":
            nullable = True
        else:
            out.add(raw)
    elif isinstance(raw, list):
        for item in raw:
            if item == "null":
                nullable = True
            elif isinstance(item, str):
                out.add(item)
    elif "properties" in schema:
        out.add("object")
    elif "items" in schema:
        out.add("array")
    return out, nullable


def synthesize_from_schema(
    schema: dict[str, Any] | None,
    *,
    prop_name: str = "",
    seed: int = 1,
    depth: int = 0,
) -> Any:
    """Deterministically synthesize a realistic JSON value from an OpenAPI JSON Schema."""
    if schema is None or depth > 6 or "$circular_ref" in schema:
        return {}

    if "const" in schema:
        return copy.deepcopy(schema["const"])
    if "example" in schema:
        return copy.deepcopy(schema["example"])

    enum_vals = schema.get("enum")
    if isinstance(enum_vals, list) and enum_vals:
        return copy.deepcopy(enum_vals[(max(1, seed) - 1) % len(enum_vals)])

    if isinstance(schema.get("allOf"), list):
        merged: dict[str, Any] = {}
        for sub in schema["allOf"]:
            if isinstance(sub, dict):
                val = synthesize_from_schema(sub, prop_name=prop_name, seed=seed, depth=depth + 1)
                if isinstance(val, dict):
                    merged.update(val)
        if merged:
            return merged

    for combiner in ("oneOf", "anyOf"):
        variants = schema.get(combiner)
        if isinstance(variants, list) and variants:
            for variant in variants:
                if isinstance(variant, dict) and variant.get("type") != "null":
                    return synthesize_from_schema(
                        variant, prop_name=prop_name, seed=seed, depth=depth + 1
                    )

    kind = _primary_type(schema)
    lower_name = prop_name.lower()

    if kind == "object":
        props = schema.get("properties")
        result: dict[str, Any] = {}
        if isinstance(props, dict):
            for idx, (k, v) in enumerate(props.items()):
                if isinstance(v, dict):
                    result[str(k)] = synthesize_from_schema(
                        v, prop_name=str(k), seed=seed + idx, depth=depth + 1
                    )
        return result

    if kind == "array":
        min_items = int(schema.get("minItems", 1)) if isinstance(schema.get("minItems"), int) else 1
        max_items = int(schema.get("maxItems", 2)) if isinstance(schema.get("maxItems"), int) else 2
        count = max(min_items, min(2, max_items))
        item_schema = schema.get("items") if isinstance(schema.get("items"), dict) else {"type": "string"}
        return [
            synthesize_from_schema(
                item_schema, prop_name=prop_name, seed=seed + idx, depth=depth + 1
            )
            for idx in range(count)
        ]

    if kind == "boolean":
        if "default" in schema and isinstance(schema["default"], bool):
            return schema["default"]
        return True

    if kind in ("integer", "number"):
        if "default" in schema and isinstance(schema["default"], (int, float)):
            base_num: float = float(schema["default"])
        elif "cents" in lower_name or "budget" in lower_name:
            base_num = float(12500 * max(1, seed))
        elif "count" in lower_name or "replicas" in lower_name:
            base_num = float(2 + (seed % 5))
        elif "max" in lower_name:
            base_num = 50.0
        else:
            base_num = float(10 * max(1, seed))

        if isinstance(schema.get("minimum"), (int, float)):
            base_num = max(base_num, float(schema["minimum"]))
        if isinstance(schema.get("exclusiveMinimum"), (int, float)):
            base_num = max(base_num, float(schema["exclusiveMinimum"]) + 1.0)
        if isinstance(schema.get("maximum"), (int, float)):
            base_num = min(base_num, float(schema["maximum"]))
        if isinstance(schema.get("exclusiveMaximum"), (int, float)):
            base_num = min(base_num, float(schema["exclusiveMaximum"]) - 1.0)

        return int(base_num) if kind == "integer" else round(base_num, 2)

    if kind == "null":
        return None

    # String synthesis
    fmt = str(schema.get("format", "")).lower()
    if fmt == "uuid" or lower_name == "id" or lower_name.endswith("_id"):
        val_str = _deterministic_uuid(seed)
    elif fmt == "email" or "email" in lower_name:
        val_str = f"fleet-ops-{seed}@example.com"
    elif fmt == "date-time" or lower_name.endswith("_at"):
        day = ((max(1, seed) - 1) % 28) + 1
        val_str = f"2026-02-{day:02d}T09:30:00Z"
    elif fmt == "date":
        day = ((max(1, seed) - 1) % 28) + 1
        val_str = f"2026-02-{day:02d}"
    elif fmt in ("uri", "url") or lower_name.endswith("_url") or lower_name.endswith("_uri"):
        val_str = f"https://api.example.com/console/{seed}"
    elif fmt == "ipv4":
        val_str = "198.51.100.42"
    elif fmt == "hostname":
        val_str = "api.example.com"
    elif lower_name in ("status", "state"):
        val_str = "ready"
    elif "name" in lower_name or "title" in lower_name:
        val_str = f"acme-fleet-{seed}"
    elif "tag" in lower_name:
        val_str = f"prod-tier-{seed}"
    elif "default" in schema and isinstance(schema["default"], str):
        val_str = schema["default"]
    else:
        val_str = f"sample-{lower_name or 'value'}-{seed}"

    min_len = schema.get("minLength")
    max_len = schema.get("maxLength")
    if isinstance(min_len, int) and len(val_str) < min_len:
        val_str = val_str.ljust(min_len, "x")
    if isinstance(max_len, int) and max_len >= 0 and len(val_str) > max_len:
        val_str = val_str[:max_len]
    return val_str


def _coerce_scalar_param(raw: str, schema: dict[str, Any]) -> tuple[Any, bool]:
    """Coerce string path/query/header parameter into target schema primitive if valid."""
    types, _ = _allowed_types(schema)
    if not types or "string" in types:
        return raw, True
    if "integer" in types:
        if raw.lstrip("-").isdigit():
            return int(raw), True
        return raw, False
    if "number" in types:
        try:
            return float(raw), True
        except ValueError:
            return raw, False
    if "boolean" in types:
        low = raw.lower()
        if low in ("true", "1"):
            return True, True
        if low in ("false", "0"):
            return False, True
        return raw, False
    return raw, True


def validate_value_against_schema(
    value: Any,
    schema: dict[str, Any],
    *,
    location: str,
    issues: list[ValidationIssue],
    depth: int = 0,
) -> None:
    """Validate `value` against an OpenAPI 3.0 / 3.1 JSON Schema, appending diagnostics to `issues`."""
    if depth > 10 or "$circular_ref" in schema:
        return

    if isinstance(schema.get("allOf"), list):
        for sub in schema["allOf"]:
            if isinstance(sub, dict):
                validate_value_against_schema(
                    value, sub, location=location, issues=issues, depth=depth + 1
                )
        return

    for combiner in ("oneOf", "anyOf"):
        variants = schema.get(combiner)
        if isinstance(variants, list) and variants:
            for variant in variants:
                if isinstance(variant, dict):
                    trial: list[ValidationIssue] = []
                    validate_value_against_schema(
                        value, variant, location=location, issues=trial, depth=depth + 1
                    )
                    if not trial:
                        return
            issues.append(
                ValidationIssue(
                    location=location,
                    rule=combiner,
                    message=f"Value at `{location}` did not match any `{combiner}` schema branch.",
                )
            )
            return

    types, nullable = _allowed_types(schema)
    if value is None:
        if not nullable and types:
            issues.append(
                ValidationIssue(
                    location=location,
                    rule="nullable",
                    message=f"Null is not permitted at `{location}`.",
                )
            )
        return

    if types and not any(_matches_schema_primitive(value, exp) for exp in types):
        issues.append(
            ValidationIssue(
                location=location,
                rule="type",
                message=f"Expected type {sorted(types)!r} at `{location}`, received `{type(value).__name__}`.",
            )
        )
        return

    enum_vals = schema.get("enum")
    if isinstance(enum_vals, list) and value not in enum_vals:
        issues.append(
            ValidationIssue(
                location=location,
                rule="enum",
                message=f"Value {value!r} at `{location}` must be one of {enum_vals!r}.",
            )
        )

    if isinstance(value, str):
        min_len = schema.get("minLength")
        max_len = schema.get("maxLength")
        if isinstance(min_len, int) and len(value) < min_len:
            issues.append(
                ValidationIssue(
                    location=location,
                    rule="minLength",
                    message=f"String at `{location}` has length {len(value)} < minLength {min_len}.",
                )
            )
        if isinstance(max_len, int) and len(value) > max_len:
            issues.append(
                ValidationIssue(
                    location=location,
                    rule="maxLength",
                    message=f"String at `{location}` has length {len(value)} > maxLength {max_len}.",
                )
            )
        pattern = schema.get("pattern")
        if isinstance(pattern, str):
            try:
                if re.search(pattern, value) is None:
                    issues.append(
                        ValidationIssue(
                            location=location,
                            rule="pattern",
                            message=f"String at `{location}` does not match pattern `{pattern}`.",
                        )
                    )
            except re.error:
                pass
        fmt = str(schema.get("format", "")).lower()
        if fmt == "email" and ("@" not in value or "." not in value.split("@")[-1]):
            issues.append(
                ValidationIssue(
                    location=location,
                    rule="format",
                    message=f"Value {value!r} at `{location}` is not a valid email format.",
                )
            )
        elif fmt == "uuid" and _UUID_RE.match(value) is None:
            issues.append(
                ValidationIssue(
                    location=location,
                    rule="format",
                    message=f"Value {value!r} at `{location}` is not a valid UUID format.",
                )
            )
        elif fmt in ("uri", "url") and "://" not in value:
            issues.append(
                ValidationIssue(
                    location=location,
                    rule="format",
                    message=f"Value {value!r} at `{location}` is not a valid URI.",
                )
            )

    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        minimum = schema.get("minimum")
        maximum = schema.get("maximum")
        ex_min = schema.get("exclusiveMinimum")
        ex_max = schema.get("exclusiveMaximum")
        if isinstance(minimum, (int, float)) and value < minimum:
            issues.append(
                ValidationIssue(
                    location=location,
                    rule="minimum",
                    message=f"Number {value} at `{location}` is below minimum {minimum}.",
                )
            )
        if isinstance(maximum, (int, float)) and value > maximum:
            issues.append(
                ValidationIssue(
                    location=location,
                    rule="maximum",
                    message=f"Number {value} at `{location}` exceeds maximum {maximum}.",
                )
            )
        if isinstance(ex_min, (int, float)) and value <= ex_min:
            issues.append(
                ValidationIssue(
                    location=location,
                    rule="exclusiveMinimum",
                    message=f"Number {value} at `{location}` must be > {ex_min}.",
                )
            )
        if isinstance(ex_max, (int, float)) and value >= ex_max:
            issues.append(
                ValidationIssue(
                    location=location,
                    rule="exclusiveMaximum",
                    message=f"Number {value} at `{location}` must be < {ex_max}.",
                )
            )

    elif isinstance(value, list):
        min_items = schema.get("minItems")
        max_items = schema.get("maxItems")
        if isinstance(min_items, int) and len(value) < min_items:
            issues.append(
                ValidationIssue(
                    location=location,
                    rule="minItems",
                    message=f"Array at `{location}` has {len(value)} items < minItems {min_items}.",
                )
            )
        if isinstance(max_items, int) and len(value) > max_items:
            issues.append(
                ValidationIssue(
                    location=location,
                    rule="maxItems",
                    message=f"Array at `{location}` has {len(value)} items > maxItems {max_items}.",
                )
            )
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, elem in enumerate(value):
                validate_value_against_schema(
                    elem,
                    item_schema,
                    location=f"{location}[{idx}]",
                    issues=issues,
                    depth=depth + 1,
                )

    elif isinstance(value, dict):
        req_fields = schema.get("required")
        if isinstance(req_fields, list):
            for req_key in req_fields:
                if str(req_key) not in value:
                    issues.append(
                        ValidationIssue(
                            location=f"{location}.{req_key}",
                            rule="required",
                            message=f"Missing required property `{req_key}` at `{location}`.",
                        )
                    )
        props = _as_dict(schema.get("properties"))
        if schema.get("additionalProperties") is False and props:
            for key in value:
                if key not in props:
                    issues.append(
                        ValidationIssue(
                            location=f"{location}.{key}",
                            rule="additionalProperties",
                            message=f"Unexpected additional property `{key}` at `{location}`.",
                        )
                    )
        for key, prop_val in value.items():
            prop_schema = props.get(key)
            if isinstance(prop_schema, dict):
                validate_value_against_schema(
                    prop_val,
                    prop_schema,
                    location=f"{location}.{key}",
                    issues=issues,
                    depth=depth + 1,
                )


def _compile_path_template(path_template: str) -> tuple[re.Pattern[str], int, tuple[str, ...]]:
    """Compile `/clusters/{cluster_id}` into a regex + static segment specificity score."""
    segments = [seg for seg in path_template.strip("/").split("/") if seg]
    regex_parts: list[str] = []
    param_names: list[str] = []
    static_count = 0
    for seg in segments:
        if seg.startswith("{") and seg.endswith("}") and len(seg) > 2:
            p_name = seg[1:-1]
            param_names.append(p_name)
            regex_parts.append(f"(?P<{re.escape(p_name)}>[^/]+)")
        else:
            static_count += 1
            regex_parts.append(re.escape(seg))
    pattern_str = "^/" + "/".join(regex_parts) + "/?$" if regex_parts else "^/$"
    return re.compile(pattern_str), static_count, tuple(param_names)


class MockDeckEngine:
    """Stateful OpenAPI 3.0 / 3.1 mock REST engine with CRUD persistence, 422 validation, and chaos flags."""

    def __init__(
        self,
        spec_source: Any,
        *,
        chaos_rate: float = 0.0,
        latency_ms: int = 0,
        seed: int = 42,
    ) -> None:
        self.spec = load_spec(spec_source, resolve_refs=True)
        self.operations = extract_operations(self.spec)
        self.chaos_rate = max(0.0, min(1.0, float(chaos_rate)))
        self.latency_ms = max(0, int(latency_ms))
        self._rng = random.Random(seed)
        self._lock = threading.RLock()
        self._collections: dict[str, list[dict[str, Any]]] = {}
        self._collection_id_fields: dict[str, str] = {}
        self._collection_item_schemas: dict[str, dict[str, Any]] = {}
        self._seq_counter = 10
        self._log_seq = 0
        self._request_logs: list[RequestLogEntry] = []
        self._routes: list[tuple[re.Pattern[str], int, OperationInfo]] = []

        self._build_routes()
        self.reset()

    def _build_routes(self) -> None:
        compiled: list[tuple[re.Pattern[str], int, OperationInfo]] = []
        for op in self.operations:
            pat, static_score, _ = _compile_path_template(op.path)
            compiled.append((pat, static_score, op))
        # Sort by highest static segment count so `/items/summary` wins over `/items/{id}`
        compiled.sort(key=lambda entry: entry[1], reverse=True)
        self._routes = compiled

    @staticmethod
    def _collection_meta(path_template: str) -> tuple[str, str | None]:
        """Return `(collection_key, trailing_id_param_or_None)` for a path template."""
        stripped = "/" + path_template.strip("/")
        if stripped == "/":
            return "/", None
        parts = stripped.strip("/").split("/")
        last = parts[-1]
        if last.startswith("{") and last.endswith("}") and len(last) > 2:
            prefix = "/" + "/".join(parts[:-1]) if len(parts) > 1 else "/"
            return prefix, last[1:-1]
        return stripped, None

    def _preferred_2xx_response(self, op: OperationInfo) -> tuple[int, dict[str, Any] | None]:
        preferred_order = ["200", "201", "202", "204"]
        for code in preferred_order:
            if code in op.responses:
                schema = extract_json_media_schema(op.responses[code].get("content"))
                return int(code), schema
        for code, resp in sorted(op.responses.items()):
            if code.startswith("2") and code.isdigit():
                return int(code), extract_json_media_schema(resp.get("content"))
        return (204 if op.method == "DELETE" else 200), None

    def _infer_id_field(self, item_schema: dict[str, Any] | None, param_hint: str | None) -> str:
        props = _as_dict(item_schema.get("properties")) if isinstance(item_schema, dict) else {}
        if param_hint and param_hint in props:
            return param_hint
        if "id" in props:
            return "id"
        for key in props:
            if str(key).endswith("_id"):
                return str(key)
        return param_hint or "id"

    def reset(self) -> None:
        """Reset all stateful CRUD collections and request logs back to deterministic initial seed data."""
        with self._lock:
            self._collections.clear()
            self._collection_id_fields.clear()
            self._collection_item_schemas.clear()
            self._request_logs.clear()
            self._seq_counter = 10
            self._log_seq = 0

            param_hints: dict[str, str] = {}
            for op in self.operations:
                col_key, id_param = self._collection_meta(op.path)
                if id_param is not None:
                    param_hints[col_key] = id_param
                status, schema = self._preferred_2xx_response(op)
                if schema is None:
                    continue
                if (id_param is not None and op.method in ("GET", "PATCH", "PUT")) or (
                    id_param is None and op.method == "POST" and status in (200, 201)
                ):
                    self._collection_item_schemas.setdefault(col_key, schema)
                elif id_param is None and op.method == "GET":
                    if _primary_type(schema) == "array" and isinstance(schema.get("items"), dict):
                        self._collection_item_schemas.setdefault(col_key, schema["items"])
                    elif _primary_type(schema) == "object" and isinstance(schema.get("properties"), dict):
                        for p_val in schema["properties"].values():
                            if (
                                isinstance(p_val, dict)
                                and _primary_type(p_val) == "array"
                                and isinstance(p_val.get("items"), dict)
                            ):
                                self._collection_item_schemas.setdefault(col_key, p_val["items"])
                                break

            # Seed collections that participate in CRUD (either have item routes or POST+GET)
            methods_per_col: dict[str, set[str]] = {}
            has_item_route: set[str] = set()
            for op in self.operations:
                col_key, id_param = self._collection_meta(op.path)
                methods_per_col.setdefault(col_key, set()).add(op.method)
                if id_param is not None:
                    has_item_route.add(col_key)

            for col_key, item_schema in self._collection_item_schemas.items():
                is_crud = col_key in has_item_route or (
                    {"GET", "POST"}.issubset(methods_per_col.get(col_key, set()))
                )
                if not is_crud:
                    continue
                id_field = self._infer_id_field(item_schema, param_hints.get(col_key))
                self._collection_id_fields[col_key] = id_field
                seeded: list[dict[str, Any]] = []
                for idx in (1, 2):
                    synthesized = synthesize_from_schema(item_schema, seed=idx)
                    if isinstance(synthesized, dict):
                        id_prop_schema = (
                            item_schema.get("properties", {}).get(id_field)
                            if isinstance(item_schema.get("properties"), dict)
                            else None
                        )
                        if isinstance(id_prop_schema, dict) and _primary_type(id_prop_schema) == "integer":
                            synthesized[id_field] = idx
                        else:
                            synthesized[id_field] = _deterministic_uuid(idx)
                        seeded.append(synthesized)
                self._collections[col_key] = seeded

    def get_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return recent request log entries (newest first)."""
        with self._lock:
            return [entry.to_dict() for entry in reversed(self._request_logs[-limit:])]

    def match_operation(self, method: str, raw_path: str) -> tuple[OperationInfo | None, dict[str, str], set[str]]:
        """Match an HTTP method and URL path against OpenAPI templates."""
        clean_path = unquote(urlsplit(raw_path).path) or "/"
        method_up = method.upper()
        allowed_methods: set[str] = set()

        for pattern, _, op in self._routes:
            m = pattern.match(clean_path)
            if m is not None:
                allowed_methods.add(op.method)
                if op.method == method_up:
                    return op, m.groupdict(), allowed_methods
        return None, {}, allowed_methods

    def handle_request(
        self,
        method: str,
        raw_url: str,
        *,
        headers: dict[str, str] | None = None,
        body: Any = None,
        raw_body: bytes | str | None = None,
    ) -> MockResponse:
        """Process an HTTP request against contract validators, chaos simulator, and stateful CRUD store."""
        started = time.perf_counter()
        if self.latency_ms > 0:
            time.sleep(self.latency_ms / 1000.0)

        parsed_url = urlsplit(raw_url)
        clean_path = unquote(parsed_url.path) or "/"
        query_multi = parse_qs(parsed_url.query, keep_blank_values=True)
        query_flat = {k: vals[-1] for k, vals in query_multi.items() if vals}
        norm_headers = {k.lower(): v for k, v in (headers or {}).items()}

        op, path_params, allowed_methods = self.match_operation(method, clean_path)
        if op is None:
            if allowed_methods:
                resp = MockResponse(
                    status=405,
                    body={
                        "error": "MethodNotAllowed",
                        "status": 405,
                        "message": f"Method `{method.upper()}` not documented for `{clean_path}`.",
                        "allowed_methods": sorted(allowed_methods),
                    },
                    headers={"Allow": ", ".join(sorted(allowed_methods))},
                )
            else:
                resp = MockResponse(
                    status=404,
                    body={
                        "error": "RouteNotDocumented",
                        "status": 404,
                        "message": f"No OpenAPI path matches `{method.upper()} {clean_path}`.",
                    },
                )
            self._record_log(method.upper(), clean_path, resp, started)
            return resp

        # Optional Chaos fault injection
        with self._lock:
            inject_chaos = self.chaos_rate > 0.0 and self._rng.random() < self.chaos_rate
        if inject_chaos:
            chaos_resp = MockResponse(
                status=503,
                body={
                    "error": "ChaosFaultInjected",
                    "status": 503,
                    "operationId": op.operation_id,
                    "message": "Simulated transient upstream 503 fault injected by OpenAPIDeck chaos engine.",
                },
                headers={"X-OpenAPIDeck-Chaos": "injected", "Retry-After": "1"},
                operation_id=op.operation_id,
                chaos_injected=True,
            )
            self._record_log(op.method, clean_path, chaos_resp, started)
            return chaos_resp

        # Parse raw JSON body if needed
        parsed_body = body
        if parsed_body is None and raw_body is not None:
            text_body = (
                raw_body.decode("utf-8", errors="replace")
                if isinstance(raw_body, bytes)
                else raw_body
            )
            if text_body.strip():
                try:
                    parsed_body = json.loads(text_body)
                except json.JSONDecodeError as exc:
                    bad_json_issue = ValidationIssue(
                        location="body",
                        rule="json",
                        message=f"Malformed JSON request body: {exc.msg}.",
                    )
                    invalid_resp = MockResponse(
                        status=422,
                        body={
                            "error": "ContractValidationError",
                            "status": 422,
                            "operationId": op.operation_id,
                            "message": "Malformed JSON request payload.",
                            "issues": [bad_json_issue.to_dict()],
                        },
                        operation_id=op.operation_id,
                        validation_issues=[bad_json_issue],
                    )
                    self._record_log(op.method, clean_path, invalid_resp, started)
                    return invalid_resp

        # Validate parameters & requestBody against OpenAPI contract
        issues: list[ValidationIssue] = []
        coerced_query: dict[str, Any] = dict(query_flat)

        for param in op.parameters:
            p_name = str(param.get("name", ""))
            p_in = str(param.get("in", "query"))
            p_req = bool(param.get("required", False)) or p_in == "path"
            p_schema = _as_dict(param.get("schema"))
            loc = f"{p_in}.{p_name}"

            raw_val: str | None = None
            if p_in == "path":
                raw_val = path_params.get(p_name)
            elif p_in == "query":
                raw_val = query_flat.get(p_name)
            elif p_in == "header":
                raw_val = norm_headers.get(p_name.lower())

            if raw_val is None or raw_val == "":
                if p_req:
                    issues.append(
                        ValidationIssue(
                            location=loc,
                            rule="required",
                            message=f"Missing required `{p_in}` parameter `{p_name}`.",
                        )
                    )
                continue

            coerced_val, ok = _coerce_scalar_param(raw_val, p_schema)
            if not ok:
                issues.append(
                    ValidationIssue(
                        location=loc,
                        rule="type",
                        message=f"Parameter `{p_name}` value {raw_val!r} does not match expected schema type.",
                    )
                )
                continue
            if p_in == "query":
                coerced_query[p_name] = coerced_val
            validate_value_against_schema(coerced_val, p_schema, location=loc, issues=issues)

        if op.request_schema is not None:
            if parsed_body is None:
                if op.request_required:
                    issues.append(
                        ValidationIssue(
                            location="body",
                            rule="required",
                            message=f"Operation `{op.operation_id}` requires a JSON request body.",
                        )
                    )
            else:
                validate_value_against_schema(
                    parsed_body, op.request_schema, location="body", issues=issues
                )

        if issues:
            val_resp = MockResponse(
                status=422,
                body={
                    "error": "ContractValidationError",
                    "status": 422,
                    "operationId": op.operation_id,
                    "message": f"Request violated {len(issues)} OpenAPI contract constraint(s).",
                    "issues": [issue.to_dict() for issue in issues],
                },
                operation_id=op.operation_id,
                validation_issues=issues,
            )
            self._record_log(op.method, clean_path, val_resp, started)
            return val_resp

        # Execute against stateful CRUD collection store or deterministic synthesizer
        resp = self._execute_operation(op, path_params, coerced_query, parsed_body)
        self._record_log(op.method, clean_path, resp, started)
        return resp

    def _execute_operation(
        self,
        op: OperationInfo,
        path_params: dict[str, str],
        query: dict[str, Any],
        body: Any,
    ) -> MockResponse:
        col_key, id_param = self._collection_meta(op.path)
        status_code, resp_schema = self._preferred_2xx_response(op)

        with self._lock:
            if col_key in self._collections:
                items = self._collections[col_key]
                id_field = self._collection_id_fields.get(col_key, id_param or "id")
                item_schema = self._collection_item_schemas.get(col_key, resp_schema or {})

                # Collection-level operations (`GET /items`, `POST /items`)
                if id_param is None:
                    if op.method == "GET":
                        filtered = list(items)
                        for qk, qv in query.items():
                            if qk in ("limit", "offset", "page"):
                                continue
                            filtered = [
                                item
                                for item in filtered
                                if qk not in item or str(item.get(qk)) == str(qv)
                            ]
                        offset = int(query["offset"]) if isinstance(query.get("offset"), int) else 0
                        limit = (
                            int(query["limit"])
                            if isinstance(query.get("limit"), int)
                            else len(filtered)
                        )
                        sliced = copy.deepcopy(filtered[offset : offset + max(0, limit)])

                        if resp_schema is not None and _primary_type(resp_schema) == "object":
                            envelope = synthesize_from_schema(resp_schema, seed=1)
                            if isinstance(envelope, dict):
                                for k, v in list(envelope.items()):
                                    if isinstance(v, list):
                                        envelope[k] = sliced
                                    elif "total" in k.lower() or "count" in k.lower():
                                        envelope[k] = len(filtered)
                                return MockResponse(
                                    status=status_code,
                                    body=envelope,
                                    operation_id=op.operation_id,
                                )
                        return MockResponse(
                            status=status_code,
                            body=sliced,
                            operation_id=op.operation_id,
                        )

                    if op.method == "POST":
                        self._seq_counter += 1
                        seq = self._seq_counter
                        created = synthesize_from_schema(item_schema, seed=seq)
                        if not isinstance(created, dict):
                            created = {}
                        if isinstance(body, dict):
                            created.update(copy.deepcopy(body))

                        id_prop_schema = (
                            item_schema.get("properties", {}).get(id_field)
                            if isinstance(item_schema.get("properties"), dict)
                            else None
                        )
                        if id_field not in (body if isinstance(body, dict) else {}):
                            if (
                                isinstance(id_prop_schema, dict)
                                and _primary_type(id_prop_schema) == "integer"
                            ):
                                created[id_field] = seq
                            else:
                                created[id_field] = _deterministic_uuid(seq)
                        if "created_at" in created and not (
                            isinstance(body, dict) and "created_at" in body
                        ):
                            created["created_at"] = datetime.now(timezone.utc).strftime(
                                "%Y-%m-%dT%H:%M:%SZ"
                            )
                        items.append(created)
                        return MockResponse(
                            status=status_code if status_code in (200, 201, 202) else 201,
                            body=copy.deepcopy(created),
                            operation_id=op.operation_id,
                        )

                # Item-level operations (`GET/PATCH/PUT/DELETE /items/{id}`)
                else:
                    target_id = str(path_params.get(id_param, ""))
                    match_idx = next(
                        (
                            idx
                            for idx, item in enumerate(items)
                            if str(item.get(id_field, "")) == target_id
                        ),
                        None,
                    )
                    if match_idx is None:
                        return MockResponse(
                            status=404,
                            body={
                                "error": "NotFound",
                                "status": 404,
                                "operationId": op.operation_id,
                                "message": f"Resource `{id_field}={target_id}` not found in `{col_key}`.",
                            },
                            operation_id=op.operation_id,
                        )

                    if op.method == "GET":
                        return MockResponse(
                            status=status_code,
                            body=copy.deepcopy(items[match_idx]),
                            operation_id=op.operation_id,
                        )

                    if op.method in ("PATCH", "PUT"):
                        existing = items[match_idx]
                        if op.method == "PUT":
                            base = synthesize_from_schema(item_schema, seed=1)
                            updated = base if isinstance(base, dict) else {}
                            if isinstance(body, dict):
                                updated.update(copy.deepcopy(body))
                        else:
                            updated = copy.deepcopy(existing)
                            if isinstance(body, dict):
                                updated.update(copy.deepcopy(body))
                        updated[id_field] = existing[id_field]
                        items[match_idx] = updated
                        return MockResponse(
                            status=status_code,
                            body=copy.deepcopy(updated),
                            operation_id=op.operation_id,
                        )

                    if op.method == "DELETE":
                        removed = items.pop(match_idx)
                        if status_code == 204 or resp_schema is None:
                            return MockResponse(
                                status=204,
                                body=None,
                                operation_id=op.operation_id,
                            )
                        return MockResponse(
                            status=status_code,
                            body={"deleted": True, id_field: removed.get(id_field)},
                            operation_id=op.operation_id,
                        )

        # Fallback: non-collection deterministic schema synthesis
        if status_code == 204 or resp_schema is None:
            return MockResponse(status=status_code, body=None, operation_id=op.operation_id)
        payload = synthesize_from_schema(resp_schema, seed=1)
        if isinstance(payload, dict) and isinstance(body, dict):
            for k, v in body.items():
                if k in payload:
                    payload[k] = copy.deepcopy(v)
        return MockResponse(status=status_code, body=payload, operation_id=op.operation_id)

    def _record_log(
        self,
        method: str,
        path: str,
        resp: MockResponse,
        started: float,
    ) -> None:
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        now_iso = datetime.now(timezone.utc).strftime("%H:%M:%S")
        with self._lock:
            self._log_seq += 1
            entry = RequestLogEntry(
                id=self._log_seq,
                timestamp=now_iso,
                method=method,
                path=path,
                status=resp.status,
                operation_id=resp.operation_id or "-",
                latency_ms=elapsed_ms,
                validation_issues=len(resp.validation_issues),
                chaos_injected=resp.chaos_injected,
            )
            self._request_logs.append(entry)
            if len(self._request_logs) > 200:
                self._request_logs = self._request_logs[-200:]


class DeckThreadingHTTPServer(ThreadingHTTPServer):
    """Reusable ThreadingHTTPServer with clean cross-platform socket teardown."""

    allow_reuse_address = True
    daemon_threads = True


def create_mock_http_server(
    engine: MockDeckEngine,
    *,
    host: str = "127.0.0.1",
    port: int = 8000,
) -> DeckThreadingHTTPServer:
    """Create a local HTTP server backed by `MockDeckEngine`."""

    class MockRequestHandler(BaseHTTPRequestHandler):
        def _dispatch(self, method: str) -> None:
            if method == "OPTIONS":
                self.send_response(204)
                self._send_cors()
                self.end_headers()
                return

            content_len = int(self.headers.get("Content-Length", "0") or "0")
            raw_body = self.rfile.read(content_len) if content_len > 0 else b""
            req_headers = {k: v for k, v in self.headers.items()}

            mock_resp = engine.handle_request(
                method,
                self.path,
                headers=req_headers,
                raw_body=raw_body,
            )
            payload_bytes = (
                b""
                if mock_resp.body is None
                else json.dumps(mock_resp.body, indent=2).encode("utf-8")
            )

            self.send_response(mock_resp.status)
            self._send_cors()
            if mock_resp.body is not None:
                self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload_bytes)))
            self.send_header("X-OpenAPIDeck-Operation", mock_resp.operation_id or "unmatched")
            for hk, hv in mock_resp.headers.items():
                self.send_header(hk, hv)
            self.end_headers()
            if payload_bytes and method != "HEAD":
                self.wfile.write(payload_bytes)

        def _send_cors(self) -> None:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header(
                "Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS"
            )
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-API-Key")

        def do_GET(self) -> None:  # noqa: N802
            self._dispatch("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._dispatch("POST")

        def do_PUT(self) -> None:  # noqa: N802
            self._dispatch("PUT")

        def do_PATCH(self) -> None:  # noqa: N802
            self._dispatch("PATCH")

        def do_DELETE(self) -> None:  # noqa: N802
            self._dispatch("DELETE")

        def do_OPTIONS(self) -> None:  # noqa: N802
            self._dispatch("OPTIONS")

        def do_HEAD(self) -> None:  # noqa: N802
            self._dispatch("HEAD")

        def log_message(self, fmt: str, *args: Any) -> None:
            return

    return DeckThreadingHTTPServer((host, port), MockRequestHandler)


@contextmanager
def running_mock_server(
    engine: MockDeckEngine,
    *,
    host: str = "127.0.0.1",
    port: int = 0,
) -> Iterator[tuple[DeckThreadingHTTPServer, str]]:
    """Run `MockDeckEngine` on an ephemeral background port and guarantee clean shutdown."""
    server = create_mock_http_server(engine, host=host, port=port)
    bound_addr = server.server_address
    raw_host = bound_addr[0]
    bound_host = raw_host.decode("ascii") if isinstance(raw_host, bytes) else str(raw_host)
    bound_port = int(bound_addr[1])
    base_url = f"http://{bound_host}:{bound_port}"
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield server, base_url
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3.0)
