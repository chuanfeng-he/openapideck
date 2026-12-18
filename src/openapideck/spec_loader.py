"""Zero-dependency OpenAPI 3.0 / 3.1 loader (JSON, JSONC, YAML subset) and cycle-safe $ref resolver."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from openapideck.models import OperationInfo

HTTP_METHODS: tuple[str, ...] = ("get", "post", "put", "patch", "delete", "options", "head")


class SpecLoadError(ValueError):
    """Raised when an OpenAPI document cannot be parsed or validated."""


def strip_jsonc(raw: str) -> str:
    """Strip `//` and `/* ... */` comments and trailing commas outside JSON string literals."""
    out: list[str] = []
    i = 0
    n = len(raw)
    in_str = False
    escape = False

    while i < n:
        ch = raw[i]
        if in_str:
            out.append(ch)
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            i += 1
            continue

        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue

        if ch == "/" and i + 1 < n and raw[i + 1] == "/":
            i += 2
            while i < n and raw[i] not in ("\n", "\r"):
                i += 1
            continue

        if ch == "/" and i + 1 < n and raw[i + 1] == "*":
            i += 2
            while i + 1 < n and not (raw[i] == "*" and raw[i + 1] == "/"):
                if raw[i] == "\n":
                    out.append("\n")
                i += 1
            i += 2
            continue

        out.append(ch)
        i += 1

    cleaned = "".join(out)
    # Second pass: remove trailing commas before } or ] outside strings
    final: list[str] = []
    in_str = False
    escape = False
    m = len(cleaned)
    j = 0
    while j < m:
        ch = cleaned[j]
        if in_str:
            final.append(ch)
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            j += 1
            continue
        if ch == '"':
            in_str = True
            final.append(ch)
            j += 1
            continue
        if ch == ",":
            k = j + 1
            while k < m and cleaned[k] in (" ", "\t", "\r", "\n"):
                k += 1
            if k < m and cleaned[k] in ("}", "]"):
                j += 1
                continue
        final.append(ch)
        j += 1
    return "".join(final)


def _strip_yaml_comment(line: str) -> str:
    in_single = False
    in_double = False
    escape = False
    for idx, ch in enumerate(line):
        if in_double:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == "#" and (idx == 0 or line[idx - 1].isspace()):
                return line[:idx].rstrip()
    return line.rstrip()


def _split_yaml_key_val(content: str) -> tuple[str, str] | None:
    in_single = False
    in_double = False
    escape = False
    depth = 0
    for idx, ch in enumerate(content):
        if in_double:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_double = False
            continue
        if in_single:
            if ch == "'":
                in_single = False
            continue
        if ch == '"':
            in_double = True
        elif ch == "'":
            in_single = True
        elif ch in ("{", "["):
            depth += 1
        elif ch in ("}", "]"):
            depth = max(0, depth - 1)
        elif (
            ch == ":"
            and depth == 0
            and (idx + 1 == len(content) or content[idx + 1].isspace())
        ):
            raw_key = content[:idx].strip()
            raw_val = content[idx + 1 :].strip()
            if (raw_key.startswith('"') and raw_key.endswith('"')) or (
                raw_key.startswith("'") and raw_key.endswith("'")
            ):
                raw_key = raw_key[1:-1]
            return raw_key, raw_val
    return None


def _split_flow_items(inner: str) -> list[str]:
    items: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    escape = False
    depth = 0
    for ch in inner:
        if in_double:
            buf.append(ch)
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_double = False
            continue
        if in_single:
            buf.append(ch)
            if ch == "'":
                in_single = False
            continue
        if ch == '"':
            in_double = True
            buf.append(ch)
        elif ch == "'":
            in_single = True
            buf.append(ch)
        elif ch in ("{", "["):
            depth += 1
            buf.append(ch)
        elif ch in ("}", "]"):
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == "," and depth == 0:
            piece = "".join(buf).strip()
            if piece:
                items.append(piece)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        items.append(tail)
    return items


def _parse_yaml_scalar(token: str) -> Any:
    val = token.strip()
    if val == "" or val in ("null", "Null", "NULL", "~"):
        return None
    if val in ("true", "True", "TRUE"):
        return True
    if val in ("false", "False", "FALSE"):
        return False
    if val.startswith('"') and val.endswith('"') and len(val) >= 2:
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return val[1:-1]
    if val.startswith("'") and val.endswith("'") and len(val) >= 2:
        return val[1:-1].replace("''", "'")
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [_parse_yaml_scalar(part) for part in _split_flow_items(inner)]
    if val.startswith("{") and val.endswith("}"):
        inner = val[1:-1].strip()
        if not inner:
            return {}
        obj: dict[str, Any] = {}
        for part in _split_flow_items(inner):
            kv = _split_yaml_key_val(part)
            if kv is None:
                raise SpecLoadError(f"Invalid inline YAML mapping entry: {part!r}")
            obj[kv[0]] = _parse_yaml_scalar(kv[1])
        return obj
    # Numbers (avoid treating version strings like 3.1.0 as float, which fails float() anyway)
    if val.lstrip("-").isdigit():
        try:
            return int(val)
        except ValueError:
            pass
    try:
        if "." in val or "e" in val.lower():
            return float(val)
    except ValueError:
        pass
    return val


def parse_yaml_subset(text: str) -> Any:
    """Parse an indentation-based YAML subset sufficient for OpenAPI 3.0 / 3.1 specs."""
    raw_lines = text.splitlines()
    lines: list[tuple[int, str]] = []
    idx = 0
    total = len(raw_lines)

    while idx < total:
        raw = raw_lines[idx]
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raise SpecLoadError(f"YAML tabs are not permitted for indentation (line {idx + 1}).")
        cleaned = _strip_yaml_comment(raw)
        stripped = cleaned.strip()
        if not stripped or stripped in ("---", "..."):
            idx += 1
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        lines.append((indent, stripped))
        idx += 1

    if not lines:
        raise SpecLoadError("Empty OpenAPI YAML document.")

    def parse_block(pos: int, base_indent: int) -> tuple[Any, int]:
        if pos >= len(lines):
            return {}, pos
        first_indent, first_text = lines[pos]
        if first_indent < base_indent:
            return {}, pos

        is_seq = first_text == "-" or first_text.startswith("- ")
        if is_seq:
            seq: list[Any] = []
            cur = pos
            while cur < len(lines):
                ind, txt = lines[cur]
                if ind < first_indent:
                    break
                if ind > first_indent:
                    raise SpecLoadError(f"Unexpected indentation in YAML list near: {txt!r}")
                if not (txt == "-" or txt.startswith("- ")):
                    break
                item_rest = txt[1:].strip()
                cur += 1
                if not item_rest:
                    child, cur = parse_block(cur, first_indent + 1)
                    seq.append(child)
                    continue
                kv = _split_yaml_key_val(item_rest)
                if kv is not None:
                    k, v = kv
                    item_map: dict[str, Any] = {}
                    if v == "":
                        if cur < len(lines) and lines[cur][0] > first_indent:
                            child_val, cur = parse_block(cur, first_indent + 1)
                            item_map[k] = child_val
                        else:
                            item_map[k] = None
                    else:
                        item_map[k] = _parse_yaml_scalar(v)
                    # Consume sibling keys aligned inside this sequence item
                    if cur < len(lines) and lines[cur][0] > first_indent:
                        sub_indent = lines[cur][0]
                        extra, cur = parse_block(cur, sub_indent)
                        if isinstance(extra, dict):
                            item_map.update(extra)
                    seq.append(item_map)
                else:
                    seq.append(_parse_yaml_scalar(item_rest))
            return seq, cur

        mapping: dict[str, Any] = {}
        cur = pos
        while cur < len(lines):
            ind, txt = lines[cur]
            if ind < first_indent:
                break
            if ind > first_indent:
                raise SpecLoadError(f"Unexpected indentation in YAML mapping near: {txt!r}")
            if txt == "-" or txt.startswith("- "):
                break
            kv = _split_yaml_key_val(txt)
            if kv is None:
                raise SpecLoadError(f"Expected YAML key-value mapping entry near: {txt!r}")
            key, val_part = kv
            cur += 1
            if val_part in ("|", ">", "|-", ">-"):
                fold = val_part.startswith(">")
                block_parts: list[str] = []
                if cur < len(lines) and lines[cur][0] > first_indent:
                    scalar_indent = lines[cur][0]
                    while cur < len(lines) and lines[cur][0] >= scalar_indent:
                        block_parts.append(lines[cur][1])
                        cur += 1
                joiner = " " if fold else "\n"
                mapping[key] = joiner.join(block_parts)
            elif val_part == "":
                if cur < len(lines) and lines[cur][0] > first_indent:
                    child, cur = parse_block(cur, first_indent + 1)
                    mapping[key] = child
                else:
                    mapping[key] = {}
            else:
                mapping[key] = _parse_yaml_scalar(val_part)
        return mapping, cur

    parsed, _ = parse_block(0, lines[0][0])
    return parsed


def parse_spec_text(text: str, source_name: str = "<memory>") -> dict[str, Any]:
    """Parse an OpenAPI 3.0 / 3.1 JSON, JSONC, or YAML string into a dictionary."""
    stripped = text.lstrip()
    if not stripped:
        raise SpecLoadError(f"OpenAPI specification {source_name} is empty.")

    doc: Any = None
    if stripped[0] in ("{", "[") or stripped.startswith("//") or stripped.startswith("/*"):
        try:
            doc = json.loads(stripped)
        except json.JSONDecodeError:
            try:
                doc = json.loads(strip_jsonc(stripped))
            except json.JSONDecodeError as exc:
                raise SpecLoadError(
                    f"Invalid JSON/JSONC OpenAPI specification in {source_name}: {exc}"
                ) from exc
    else:
        doc = parse_yaml_subset(text)

    return validate_openapi_root(doc, source_name=source_name)


def validate_openapi_root(doc: Any, source_name: str = "<memory>") -> dict[str, Any]:
    """Ensure the parsed document is a valid OpenAPI 3.0 / 3.1 root mapping."""
    if not isinstance(doc, dict):
        raise SpecLoadError(f"OpenAPI root in {source_name} must be an object/mapping.")
    openapi_ver = doc.get("openapi")
    if not isinstance(openapi_ver, str) or not openapi_ver.startswith("3."):
        raise SpecLoadError(
            f"Unsupported or missing `openapi` version in {source_name}: {openapi_ver!r} (expected 3.0.x or 3.1.x)."
        )
    if "paths" not in doc and "webhooks" not in doc:
        raise SpecLoadError(f"OpenAPI specification {source_name} must define `paths` or `webhooks`.")
    if "paths" in doc and not isinstance(doc["paths"], dict):
        raise SpecLoadError(f"`paths` in {source_name} must be an object.")
    return doc


def _resolve_json_pointer(root: dict[str, Any], ref: str) -> Any:
    if not ref.startswith("#/"):
        if ref == "#":
            return root
        raise SpecLoadError(f"Unsupported external or relative $ref pointer: {ref!r}")
    tokens = ref[2:].split("/")
    cur: Any = root
    for raw_token in tokens:
        token = raw_token.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict) and token in cur:
            cur = cur[token]
        elif isinstance(cur, list) and token.isdigit() and int(token) < len(cur):
            cur = cur[int(token)]
        else:
            raise SpecLoadError(f"Unresolvable $ref pointer {ref!r} at segment {token!r}.")
    return cur


def resolve_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Return a deep-resolved copy of an OpenAPI spec with circular `$ref` cycle protection."""
    validate_openapi_root(spec)
    root = copy.deepcopy(spec)

    def _walk(node: Any, stack: frozenset[str]) -> Any:
        if isinstance(node, list):
            return [_walk(item, stack) for item in node]
        if not isinstance(node, dict):
            return node

        if "$ref" in node and isinstance(node["$ref"], str):
            ref_str = node["$ref"]
            siblings = {k: _walk(v, stack) for k, v in node.items() if k != "$ref"}
            if ref_str in stack:
                cycle_marker: dict[str, Any] = {
                    "$circular_ref": ref_str,
                    "type": "object",
                    "description": f"Circular reference to {ref_str}",
                }
                cycle_marker.update(siblings)
                return cycle_marker
            target = copy.deepcopy(_resolve_json_pointer(root, ref_str))
            resolved_target = _walk(target, stack | {ref_str})
            if isinstance(resolved_target, dict) and siblings:
                merged = dict(resolved_target)
                merged.update(siblings)
                return merged
            return resolved_target

        return {k: _walk(v, stack) for k, v in node.items()}

    resolved = _walk(root, frozenset())
    assert isinstance(resolved, dict)
    return resolved


def load_spec(
    source: str | Path | dict[str, Any],
    *,
    resolve_refs: bool = True,
) -> dict[str, Any]:
    """Load an OpenAPI 3.0 / 3.1 spec from a file path, dict, or raw text."""
    if isinstance(source, dict):
        doc = validate_openapi_root(copy.deepcopy(source))
    elif isinstance(source, Path):
        if not source.is_file():
            raise SpecLoadError(f"OpenAPI specification file not found: {source}")
        text = source.read_text(encoding="utf-8")
        doc = parse_spec_text(text, source_name=source.name)
    else:
        candidate = Path(source)
        if "\n" not in source and not source.lstrip().startswith("{") and candidate.is_file():
            text = candidate.read_text(encoding="utf-8")
            doc = parse_spec_text(text, source_name=candidate.name)
        else:
            doc = parse_spec_text(source, source_name="<string>")

    return resolve_spec(doc) if resolve_refs else doc


def extract_json_media_schema(content_obj: Any) -> dict[str, Any] | None:
    """Extract the JSON Schema object from an OpenAPI `content` mapping (`application/json` or `+json`)."""
    if not isinstance(content_obj, dict):
        return None
    for media_type, media_val in content_obj.items():
        mt_lower = str(media_type).lower()
        if (mt_lower == "application/json" or "json" in mt_lower) and isinstance(media_val, dict):
            schema = media_val.get("schema")
            if isinstance(schema, dict):
                return schema
    return None


def default_operation_id(method: str, path: str) -> str:
    """Synthesize a deterministic camel/snake operation identifier when omitted."""
    cleaned = [
        seg.strip("{}").replace("-", "_")
        for seg in path.strip("/").split("/")
        if seg
    ]
    suffix = "_".join(cleaned) if cleaned else "root"
    return f"{method.lower()}_{suffix}"


def extract_operations(spec: dict[str, Any]) -> list[OperationInfo]:
    """Extract normalized `OperationInfo` records from a resolved OpenAPI specification."""
    paths = spec.get("paths")
    if not isinstance(paths, dict):
        return []

    global_security_raw = spec.get("security")
    global_security: list[dict[str, list[str]]] = []
    if isinstance(global_security_raw, list):
        for entry in global_security_raw:
            if isinstance(entry, dict):
                global_security.append(
                    {str(k): [str(s) for s in v] for k, v in entry.items() if isinstance(v, list)}
                )

    operations: list[OperationInfo] = []
    for path_key, path_item in paths.items():
        if not isinstance(path_item, dict):
            continue
        path_params_raw = path_item.get("parameters", [])
        merged_params_map: dict[tuple[str, str], dict[str, Any]] = {}
        if isinstance(path_params_raw, list):
            for p in path_params_raw:
                if isinstance(p, dict) and "name" in p and "in" in p:
                    merged_params_map[(str(p["name"]), str(p["in"]))] = p

        for method in HTTP_METHODS:
            op = path_item.get(method)
            if not isinstance(op, dict):
                continue

            op_params_map = dict(merged_params_map)
            op_params_raw = op.get("parameters", [])
            if isinstance(op_params_raw, list):
                for p in op_params_raw:
                    if isinstance(p, dict) and "name" in p and "in" in p:
                        op_params_map[(str(p["name"]), str(p["in"]))] = p

            raw_op_id = op.get("operationId")
            op_id = (
                str(raw_op_id).strip()
                if isinstance(raw_op_id, str) and raw_op_id.strip()
                else default_operation_id(method, str(path_key))
            )

            req_body = op.get("requestBody") if isinstance(op.get("requestBody"), dict) else None
            req_schema = (
                extract_json_media_schema(req_body.get("content")) if req_body is not None else None
            )
            req_required = bool(req_body.get("required", False)) if req_body is not None else False

            raw_responses = op.get("responses")
            responses: dict[str, dict[str, Any]] = {}
            if isinstance(raw_responses, dict):
                for status_key, resp_obj in raw_responses.items():
                    if isinstance(resp_obj, dict):
                        responses[str(status_key)] = resp_obj

            # Security inheritance: explicit `security: []` disables global auth!
            if "security" in op and isinstance(op["security"], list):
                eff_sec: list[dict[str, list[str]]] = []
                for entry in op["security"]:
                    if isinstance(entry, dict):
                        eff_sec.append(
                            {
                                str(k): [str(s) for s in v]
                                for k, v in entry.items()
                                if isinstance(v, list)
                            }
                        )
            else:
                eff_sec = list(global_security)

            raw_tags = op.get("tags")
            tags = (
                tuple(str(t) for t in raw_tags if isinstance(t, str))
                if isinstance(raw_tags, list) and raw_tags
                else ("default",)
            )

            operations.append(
                OperationInfo(
                    method=method.upper(),
                    path=str(path_key),
                    operation_id=op_id,
                    summary=str(op.get("summary", "")),
                    description=str(op.get("description", "")),
                    tags=tags,
                    parameters=tuple(op_params_map.values()),
                    request_body=req_body,
                    request_schema=req_schema,
                    request_required=req_required,
                    responses=responses,
                    security=tuple(eff_sec),
                    deprecated=bool(op.get("deprecated", False)),
                )
            )

    return operations
