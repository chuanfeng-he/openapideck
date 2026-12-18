"""Policy-Guarded OpenAPI-to-MCP `stdio` Server with read-only defaults, SSRF protection, and auth redaction."""

from __future__ import annotations

import ipaddress
import json
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, BinaryIO

from openapideck.contract_diff import diff_specs
from openapideck.demo_specs import get_demo_spec_v1, get_demo_spec_v2
from openapideck.mock_engine import MockDeckEngine, synthesize_from_schema
from openapideck.models import OperationInfo
from openapideck.studio_server import build_operation_mcp_schema

_SENSITIVE_HEADER_TOKENS: tuple[str, ...] = (
    "authorization",
    "cookie",
    "set-cookie",
    "api-key",
    "apikey",
    "token",
    "secret",
    "password",
)

_BLOCKED_HOST_SUFFIXES: tuple[str, ...] = (
    ".local",
    ".internal",
    ".localhost",
)


class MCPPolicyError(PermissionError):
    """Raised when an MCP tool call violates method policy or SSRF host protections."""


def redact_headers(headers: dict[str, str] | None) -> dict[str, str]:
    """Redact authentication, cookie, and secret headers from diagnostics and MCP outputs."""
    if not headers:
        return {}
    redacted: dict[str, str] = {}
    for key, val in headers.items():
        low = key.lower()
        if any(tok in low for tok in _SENSITIVE_HEADER_TOKENS):
            redacted[key] = "[REDACTED]"
        else:
            redacted[key] = val
    return redacted


def _check_ip_safety(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address,
    *,
    allow_loopback: bool,
) -> None:
    if ip_obj.is_link_local or ip_obj.is_unspecified or ip_obj.is_multicast or ip_obj.is_reserved:
        raise MCPPolicyError(
            f"SSRF guard blocked non-routable / metadata IP address `{ip_obj}`."
        )
    if ip_obj.is_loopback:
        if not allow_loopback:
            raise MCPPolicyError(
                f"SSRF guard blocked loopback address `{ip_obj}` (pass `--allow-loopback` only for local dev)."
            )
        return
    if ip_obj.is_private:
        raise MCPPolicyError(
            f"SSRF guard blocked private network IP address `{ip_obj}`."
        )


def validate_upstream_url(
    url: str,
    *,
    allow_loopback: bool = False,
    resolve_dns: bool = True,
) -> str:
    """Validate an upstream URL against SSRF, scheme, credential, and internal IP policies."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("https", "http"):
        raise MCPPolicyError(f"Unsupported upstream URL scheme `{parsed.scheme}` (only http/https permitted).")
    if parsed.username or parsed.password:
        raise MCPPolicyError("Embedded credentials in upstream URL are forbidden by MCP security policy.")
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise MCPPolicyError("Upstream URL is missing a valid hostname.")

    if ".." in urllib.parse.unquote(parsed.path).split("/"):
        raise MCPPolicyError("Path traversal segment `..` is forbidden in upstream URL.")

    if hostname == "localhost" or hostname.endswith(".localhost"):
        if not allow_loopback:
            raise MCPPolicyError("SSRF guard blocked `localhost` target.")
        return url

    if any(hostname.endswith(sfx) for sfx in _BLOCKED_HOST_SUFFIXES):
        raise MCPPolicyError(f"SSRF guard blocked internal hostname `{hostname}`.")

    # Literal IP check
    try:
        literal_ip = ipaddress.ip_address(hostname)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        _check_ip_safety(literal_ip, allow_loopback=allow_loopback)
        return url

    if resolve_dns:
        try:
            addr_infos = socket.getaddrinfo(hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
        except socket.gaierror as exc:
            raise MCPPolicyError(f"Unable to resolve upstream hostname `{hostname}`: {exc}") from exc
        for info in addr_infos:
            ip_str = str(info[4][0]).split("%")[0]
            resolved_ip = ipaddress.ip_address(ip_str)
            _check_ip_safety(resolved_ip, allow_loopback=allow_loopback)

    return url


class OpenAPIDeckMCPServer:
    """JSON-RPC 2.0 MCP server bridging an OpenAPI contract with read-only defaults & SSRF guards."""

    def __init__(
        self,
        spec_source: Any,
        *,
        allow_methods: set[str] | None = None,
        allow_write: bool = False,
        base_url: str | None = None,
        allow_loopback: bool = False,
        default_headers: dict[str, str] | None = None,
    ) -> None:
        self.engine = MockDeckEngine(spec_source)
        if allow_write and allow_methods is None:
            self.allow_methods = {"GET", "POST", "PUT", "PATCH", "DELETE"}
        elif allow_methods is not None:
            self.allow_methods = {m.upper() for m in allow_methods}
        else:
            self.allow_methods = {"GET"}

        self.allow_loopback = allow_loopback
        self.default_headers = dict(default_headers or {})
        self.base_url: str | None = None
        if base_url:
            cleaned = base_url.rstrip("/")
            validate_upstream_url(cleaned, allow_loopback=allow_loopback, resolve_dns=False)
            self.base_url = cleaned

        self._ops_by_id: dict[str, OperationInfo] = {
            op.operation_id: op for op in self.engine.operations
        }

    def list_tools(self) -> list[dict[str, Any]]:
        """Return MCP `tools/list` definitions (core tools + policy-permitted API operations)."""
        tools: list[dict[str, Any]] = [
            {
                "name": "oas_list_operations",
                "description": "List OpenAPI endpoints, operationIds, summaries, and MCP read/write policy status.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "tag": {"type": "string", "description": "Optional tag filter."},
                        "method": {"type": "string", "description": "Optional HTTP method filter."},
                    },
                },
            },
            {
                "name": "oas_inspect_operation",
                "description": "Inspect full resolved parameters, request/response JSON schemas, and synthesized payload for an operation.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "operation_id": {"type": "string", "description": "Target operationId."},
                    },
                    "required": ["operation_id"],
                },
            },
            {
                "name": "oas_diff_contracts",
                "description": "Run OAS001-OAS008 breaking-change and agent-safety audit between two OpenAPI specs (or pass `demo: true`).",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "old_spec": {"type": "string", "description": "Baseline OpenAPI JSON/YAML text."},
                        "new_spec": {"type": "string", "description": "Candidate OpenAPI JSON/YAML text."},
                        "demo": {"type": "boolean", "description": "Audit built-in Acme Fleet v1.0 -> v2.0 demo."},
                    },
                },
            },
        ]

        for op in self.engine.operations:
            if op.method in self.allow_methods:
                schema_meta = build_operation_mcp_schema(op, allow_methods=self.allow_methods)
                tools.append(
                    {
                        "name": schema_meta["name"],
                        "description": f"[{op.method} {op.path}] {schema_meta['description']}",
                        "inputSchema": schema_meta["inputSchema"],
                    }
                )
        return tools

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        """Execute an MCP tool call and return an MCP content envelope."""
        args = arguments or {}
        try:
            if name == "oas_list_operations":
                payload = self._tool_list_operations(args)
            elif name == "oas_inspect_operation":
                payload = self._tool_inspect_operation(args)
            elif name == "oas_diff_contracts":
                payload = self._tool_diff_contracts(args)
            elif name.startswith("api_"):
                op_id = name[4:]
                payload = self._tool_invoke_api(op_id, args)
            else:
                return self._error_content(f"Unknown MCP tool `{name}`.")
            return {
                "content": [{"type": "text", "text": json.dumps(payload, indent=2)}],
                "isError": False,
            }
        except MCPPolicyError as exc:
            return self._error_content(f"PolicyDenied: {exc}")
        except Exception as exc:
            return self._error_content(f"ToolExecutionError: {exc}")

    @staticmethod
    def _error_content(message: str) -> dict[str, Any]:
        return {
            "content": [{"type": "text", "text": json.dumps({"error": message}, indent=2)}],
            "isError": True,
        }

    def _tool_list_operations(self, args: dict[str, Any]) -> dict[str, Any]:
        tag_filter = str(args.get("tag", "")).strip().lower()
        method_filter = str(args.get("method", "")).strip().upper()
        items: list[dict[str, Any]] = []
        for op in self.engine.operations:
            if tag_filter and not any(t.lower() == tag_filter for t in op.tags):
                continue
            if method_filter and op.method != method_filter:
                continue
            items.append(
                {
                    "operationId": op.operation_id,
                    "method": op.method,
                    "path": op.path,
                    "summary": op.summary,
                    "tags": list(op.tags),
                    "mcp_tool": f"api_{op.operation_id}",
                    "mcp_allowed": op.method in self.allow_methods,
                }
            )
        return {
            "allowed_methods": sorted(self.allow_methods),
            "backend": self.base_url or "mock://in-memory-stateful-store",
            "count": len(items),
            "operations": items,
        }

    def _tool_inspect_operation(self, args: dict[str, Any]) -> dict[str, Any]:
        op_id = str(args.get("operation_id", "")).strip()
        op = self._ops_by_id.get(op_id)
        if op is None:
            raise KeyError(f"Operation `{op_id}` not found in loaded OpenAPI contract.")
        return {
            "operationId": op.operation_id,
            "method": op.method,
            "path": op.path,
            "summary": op.summary,
            "description": op.description,
            "security": list(op.security),
            "parameters": list(op.parameters),
            "requestRequired": op.request_required,
            "requestSchema": op.request_schema,
            "sampleRequestBody": (
                synthesize_from_schema(op.request_schema, seed=1)
                if op.request_schema is not None
                else None
            ),
            "responses": op.responses,
            "mcp_allowed": op.method in self.allow_methods,
        }

    def _tool_diff_contracts(self, args: dict[str, Any]) -> dict[str, Any]:
        if args.get("demo") is True or (not args.get("old_spec") and not args.get("new_spec")):
            report = diff_specs(get_demo_spec_v1(), get_demo_spec_v2())
            return report.to_dict()
        old_raw = args.get("old_spec")
        new_raw = args.get("new_spec")
        if not isinstance(old_raw, str) or not isinstance(new_raw, str):
            raise ValueError("Provide both `old_spec` and `new_spec` strings, or `demo: true`.")
        return diff_specs(old_raw, new_raw).to_dict()

    def _tool_invoke_api(self, op_id: str, args: dict[str, Any]) -> dict[str, Any]:
        op = self._ops_by_id.get(op_id)
        if op is None:
            raise KeyError(f"Operation `{op_id}` does not exist in OpenAPI contract.")
        if op.method not in self.allow_methods:
            raise MCPPolicyError(
                f"HTTP method `{op.method}` on `{op.operation_id}` is blocked by read-only MCP policy "
                f"(allowed: {sorted(self.allow_methods)})."
            )

        rel_path = op.path
        query_params: dict[str, str] = {}
        req_headers: dict[str, str] = dict(self.default_headers)

        for param in op.parameters:
            p_name = str(param.get("name", ""))
            p_in = str(param.get("in", "query"))
            if p_name not in args or args[p_name] is None:
                continue
            val_str = str(args[p_name])
            if p_in == "path":
                if "/" in val_str or ".." in val_str:
                    raise MCPPolicyError(f"Path parameter `{p_name}` contains forbidden traversal characters.")
                rel_path = rel_path.replace("{" + p_name + "}", urllib.parse.quote(val_str, safe=""))
            elif p_in == "query":
                query_params[p_name] = val_str
            elif p_in == "header":
                req_headers[p_name] = val_str

        full_rel = (
            f"{rel_path}?{urllib.parse.urlencode(query_params)}"
            if query_params
            else rel_path
        )
        body_payload = args.get("body")

        if self.base_url is None:
            mock_resp = self.engine.handle_request(
                op.method,
                full_rel,
                headers=req_headers,
                body=body_payload,
            )
            return {
                "backend": "mock",
                "operationId": op.operation_id,
                "status": mock_resp.status,
                "requestHeaders": redact_headers(req_headers),
                "body": mock_resp.body,
            }

        target_url = f"{self.base_url}{full_rel}"
        validate_upstream_url(target_url, allow_loopback=self.allow_loopback, resolve_dns=True)

        encoded_body: bytes | None = None
        if body_payload is not None:
            encoded_body = json.dumps(body_payload).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")

        req = urllib.request.Request(
            target_url,
            data=encoded_body,
            headers=req_headers,
            method=op.method,
        )
        try:
            with urllib.request.urlopen(req, timeout=10.0) as resp:  # noqa: S310
                status = int(resp.status)
                resp_headers = redact_headers(dict(resp.headers.items()))
                raw_bytes = resp.read(1_048_576)
        except urllib.error.HTTPError as exc:
            status = int(exc.code)
            resp_headers = redact_headers(dict(exc.headers.items())) if exc.headers else {}
            raw_bytes = exc.read(1_048_576)

        text_out = raw_bytes.decode("utf-8", errors="replace")
        try:
            parsed_out: Any = json.loads(text_out) if text_out.strip() else None
        except json.JSONDecodeError:
            parsed_out = text_out

        return {
            "backend": self.base_url,
            "operationId": op.operation_id,
            "status": status,
            "requestHeaders": redact_headers(req_headers),
            "responseHeaders": resp_headers,
            "body": parsed_out,
        }

    def handle_rpc_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """Process a single JSON-RPC 2.0 request or notification."""
        method = message.get("method")
        msg_id = message.get("id")

        # Notifications do not expect a response
        if msg_id is None and isinstance(method, str) and method.startswith("notifications/"):
            return None

        if method == "initialize":
            raw_params = message.get("params")
            params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
            client_proto = str(params.get("protocolVersion", "2024-11-05"))
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": client_proto,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "openapideck", "version": "0.1.0"},
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {"tools": self.list_tools()},
            }

        if method == "tools/call":
            raw_params = message.get("params")
            params = raw_params if isinstance(raw_params, dict) else {}
            tool_name = str(params.get("name", ""))
            raw_args = params.get("arguments")
            tool_args: dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": self.call_tool(tool_name, tool_args),
            }

        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }


def serve_mcp_stdio(
    server: OpenAPIDeckMCPServer,
    *,
    in_stream: BinaryIO | None = None,
    out_stream: BinaryIO | None = None,
) -> None:
    """Serve JSON-RPC 2.0 MCP messages over stdio (supports both newline JSON and Content-Length framing)."""
    reader = in_stream or sys.stdin.buffer
    writer = out_stream or sys.stdout.buffer

    while True:
        first_line = reader.readline()
        if not first_line:
            break
        stripped = first_line.strip()
        if not stripped:
            continue

        use_content_length = False
        if stripped.lower().startswith(b"content-length:"):
            use_content_length = True
            length = int(stripped.split(b":", 1)[1].strip())
            # Consume remaining headers up to blank line
            while True:
                hdr_line = reader.readline()
                if not hdr_line or hdr_line in (b"\r\n", b"\n"):
                    break
            body_bytes = reader.read(length)
        else:
            body_bytes = stripped

        try:
            payload = json.loads(body_bytes.decode("utf-8"))
        except json.JSONDecodeError:
            err_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error"},
            }
            _write_rpc(writer, err_resp, content_length=use_content_length)
            continue

        if not isinstance(payload, dict):
            continue

        resp = server.handle_rpc_message(payload)
        if resp is not None:
            _write_rpc(writer, resp, content_length=use_content_length)


def _write_rpc(writer: BinaryIO, resp: dict[str, Any], *, content_length: bool) -> None:
    encoded = json.dumps(resp).encode("utf-8")
    if content_length:
        header = f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii")
        writer.write(header + encoded)
    else:
        writer.write(encoded + b"\n")
    writer.flush()
