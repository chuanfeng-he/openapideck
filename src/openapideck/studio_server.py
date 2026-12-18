"""Zero-Build Dark-Mode Interactive API Explorer & Mock Flight-Deck (`openapideck studio`)."""

from __future__ import annotations

import copy
import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler
from typing import Any
from urllib.parse import urlsplit

from openapideck.mock_engine import (
    DeckThreadingHTTPServer,
    MockDeckEngine,
    synthesize_from_schema,
)
from openapideck.models import OperationInfo
from openapideck.spec_linter import lint_spec
from openapideck.spec_loader import extract_json_media_schema


def build_operation_mcp_schema(
    op: OperationInfo,
    *,
    allow_methods: set[str] | None = None,
) -> dict[str, Any]:
    """Build the policy-annotated MCP tool JSON Schema for an OpenAPI operation."""
    permitted = {m.upper() for m in (allow_methods or {"GET"})}
    props: dict[str, Any] = {}
    required: list[str] = []

    for param in op.parameters:
        p_name = str(param.get("name", ""))
        p_in = str(param.get("in", "query"))
        p_req = bool(param.get("required", False)) or p_in == "path"
        raw_schema = param.get("schema")
        p_schema = copy.deepcopy(raw_schema) if isinstance(raw_schema, dict) else {"type": "string"}
        p_schema["description"] = str(
            param.get("description", f"{p_in.upper()} parameter `{p_name}`")
        )
        props[p_name] = p_schema
        if p_req and p_name not in required:
            required.append(p_name)

    if op.request_schema is not None:
        props["body"] = copy.deepcopy(op.request_schema)
        if op.request_required and "body" not in required:
            required.append("body")

    return {
        "name": f"api_{op.operation_id}",
        "description": op.summary or f"{op.method} {op.path}",
        "policy": "allowed" if op.method in permitted else "blocked_write_guard",
        "method": op.method,
        "path": op.path,
        "inputSchema": {
            "type": "object",
            "properties": props,
            "required": required,
        },
    }


def _serialize_deck_state(engine: MockDeckEngine, *, standalone: bool) -> dict[str, Any]:
    raw_info = engine.spec.get("info")
    info: dict[str, Any] = raw_info if isinstance(raw_info, dict) else {}
    hygiene = lint_spec(engine.spec)
    ops_payload: list[dict[str, Any]] = []

    for op in engine.operations:
        sample_params: dict[str, Any] = {}
        for p in op.parameters:
            p_name = str(p.get("name", ""))
            p_in = str(p.get("in", "query"))
            raw_p_schema = p.get("schema")
            p_schema: dict[str, Any] = (
                raw_p_schema if isinstance(raw_p_schema, dict) else {"type": "string"}
            )
            sample_params[p_name] = {
                "in": p_in,
                "required": bool(p.get("required", False)) or p_in == "path",
                "schema": p_schema,
                "sample": synthesize_from_schema(p_schema, prop_name=p_name, seed=1),
            }

        sample_body = (
            synthesize_from_schema(op.request_schema, seed=1)
            if op.request_schema is not None
            else None
        )
        resp_schemas: dict[str, Any] = {}
        for code, resp_obj in op.responses.items():
            r_schema = extract_json_media_schema(resp_obj.get("content"))
            resp_schemas[code] = {
                "description": str(resp_obj.get("description", "")),
                "schema": r_schema,
                "sample": synthesize_from_schema(r_schema, seed=1) if r_schema else None,
            }

        ops_payload.append(
            {
                "method": op.method,
                "path": op.path,
                "operationId": op.operation_id,
                "summary": op.summary,
                "description": op.description,
                "tags": list(op.tags),
                "security": list(op.security),
                "parameters": sample_params,
                "requestRequired": op.request_required,
                "requestSchema": op.request_schema,
                "sampleBody": sample_body,
                "responses": resp_schemas,
                "mcpTool": build_operation_mcp_schema(op),
            }
        )

    # Snapshot initial seeded collections for offline standalone `--export-html` mode
    initial_collections: dict[str, Any] = {}
    for op in engine.operations:
        if op.method == "GET" and "{" not in op.path:
            res = engine.handle_request("GET", op.path)
            if res.status == 200 and isinstance(res.body, list):
                initial_collections[op.path] = res.body
    engine.reset()

    return {
        "standalone": standalone,
        "title": str(info.get("title", "OpenAPIDeck Explorer")),
        "version": str(info.get("version", "1.0.0")),
        "description": str(info.get("description", "")),
        "score": hygiene.score,
        "grade": hygiene.grade,
        "hygieneFindings": [f.to_dict() for f in hygiene.findings],
        "operations": ops_payload,
        "initialCollections": initial_collections,
    }


def render_studio_html(engine: MockDeckEngine, *, standalone: bool = False) -> str:
    """Render self-contained, zero-CDN Dark-Mode Studio Flight-Deck HTML."""
    deck_data = _serialize_deck_state(engine, standalone=standalone)
    safe_json = json.dumps(deck_data).replace("</", "<\\/")
    mode_badge = "STANDALONE STATIC DECK" if standalone else "LIVE STATEFUL MOCK SERVER"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{deck_data["title"]} — OpenAPIDeck Studio</title>
  <style>
    :root {{
      --bg: #090d16;
      --panel: #111827;
      --panel-alt: #0d1322;
      --border: #1e293b;
      --text: #f1f5f9;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --green: #10b981;
      --amber: #f59e0b;
      --red: #ef4444;
      --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      --sans: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font-family: var(--sans);
      height: 100vh;
      display: flex;
      flex-direction: column;
      overflow: hidden;
    }}
    header {{
      height: 58px;
      background: var(--panel-alt);
      border-bottom: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0 20px;
      flex-shrink: 0;
    }}
    .brand {{
      display: flex;
      align-items: center;
      gap: 12px;
      font-family: var(--mono);
      font-weight: 700;
      font-size: 14px;
    }}
    .pill {{
      padding: 3px 9px;
      border-radius: 999px;
      font-size: 11px;
      font-family: var(--mono);
      font-weight: 700;
      border: 1px solid var(--border);
      background: #0b1120;
    }}
    .pill-green {{ color: #34d399; border-color: #059669; background: rgba(16,185,129,0.1); }}
    .pill-blue {{ color: #38bdf8; border-color: #0284c7; background: rgba(56,189,248,0.1); }}
    .pill-amber {{ color: #fbbf24; border-color: #d97706; background: rgba(245,158,11,0.12); }}
    .pill-red {{ color: #f87171; border-color: #dc2626; background: rgba(239,68,68,0.12); }}
    .workspace {{
      display: grid;
      grid-template-columns: 290px 1fr 330px;
      flex: 1;
      min-height: 0;
    }}
    aside, main, .log-pane {{
      overflow-y: auto;
      padding: 16px;
    }}
    aside {{
      background: var(--panel-alt);
      border-right: 1px solid var(--border);
    }}
    .log-pane {{
      background: var(--panel-alt);
      border-left: 1px solid var(--border);
    }}
    input, textarea {{
      width: 100%;
      background: #0b1120;
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 8px 10px;
      font-family: var(--mono);
      font-size: 12px;
    }}
    textarea {{ min-height: 135px; resize: vertical; }}
    .tag-title {{
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      color: var(--muted);
      margin: 16px 0 8px;
      font-weight: 700;
    }}
    .op-item {{
      display: flex;
      align-items: center;
      gap: 8px;
      padding: 8px 10px;
      border-radius: 7px;
      cursor: pointer;
      margin-bottom: 4px;
      border: 1px solid transparent;
      font-family: var(--mono);
      font-size: 12px;
    }}
    .op-item:hover {{ background: rgba(255,255,255,0.04); }}
    .op-item.active {{ background: #162032; border-color: #334155; }}
    .m-badge {{
      font-size: 10px;
      font-weight: 700;
      padding: 2px 6px;
      border-radius: 4px;
      min-width: 48px;
      text-align: center;
    }}
    .m-GET {{ color: #38bdf8; border: 1px solid #0284c7; }}
    .m-POST {{ color: #34d399; border: 1px solid #059669; }}
    .m-PATCH, .m-PUT {{ color: #fbbf24; border: 1px solid #d97706; }}
    .m-DELETE {{ color: #f87171; border: 1px solid #dc2626; }}
    .card {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 16px;
      margin-bottom: 16px;
    }}
    .card h3 {{
      margin: 0 0 12px;
      font-size: 13px;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: #cbd5e1;
    }}
    .btn-row {{ display: flex; gap: 10px; margin-top: 12px; flex-wrap: wrap; }}
    button {{
      cursor: pointer;
      border-radius: 6px;
      border: 1px solid var(--border);
      padding: 8px 14px;
      font-family: var(--mono);
      font-size: 12px;
      font-weight: 700;
      background: #1e293b;
      color: var(--text);
    }}
    button.primary {{ background: #0284c7; border-color: #38bdf8; color: #fff; }}
    button.warn {{ background: rgba(245,158,11,0.16); border-color: #d97706; color: #fbbf24; }}
    pre {{
      background: #070a12;
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 12px;
      overflow-x: auto;
      font-family: var(--mono);
      font-size: 12px;
      line-height: 1.45;
      margin: 8px 0 0;
    }}
    .param-row {{
      display: grid;
      grid-template-columns: 150px 80px 1fr;
      gap: 10px;
      align-items: center;
      margin-bottom: 8px;
      font-size: 12px;
    }}
    .log-entry {{
      border: 1px solid var(--border);
      background: var(--panel);
      border-radius: 7px;
      padding: 9px 10px;
      margin-bottom: 8px;
      font-family: var(--mono);
      font-size: 11px;
    }}
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <span>openapideck // {deck_data["title"]}</span>
      <span class="pill pill-blue">v{deck_data["version"]}</span>
      <span class="pill pill-green">{mode_badge}</span>
    </div>
    <div style="display:flex;gap:10px;align-items:center;">
      <span class="pill pill-green">Readiness: {deck_data["score"]}/100 ({deck_data["grade"]})</span>
      <button id="resetBtn" title="Reset Stateful Mock Collections">Reset Store</button>
    </div>
  </header>
  <div class="workspace">
    <aside>
      <input id="searchInput" type="search" placeholder="Filter endpoints or operationId..." />
      <div id="navContainer"></div>
    </aside>
    <main id="mainDeck"></main>
    <section class="log-pane">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
        <strong style="font-size:12px;letter-spacing:0.06em;">LIVE MOCK REQUEST LOG</strong>
        <span id="logCount" class="pill">0</span>
      </div>
      <div id="logList"></div>
    </section>
  </div>
  <script>
    const DECK = {safe_json};
    let selectedIdx = 0;
    const localStore = JSON.parse(JSON.stringify(DECK.initialCollections || {{}}));
    const localLogs = [];

    function esc(s) {{
      return String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
    }}

    function renderNav(filter = "") {{
      const q = filter.trim().toLowerCase();
      const grouped = {{}};
      DECK.operations.forEach((op, idx) => {{
        if (q && !(op.path.toLowerCase().includes(q) || op.operationId.toLowerCase().includes(q) || op.method.toLowerCase().includes(q))) return;
        const tag = (op.tags && op.tags[0]) || "default";
        (grouped[tag] = grouped[tag] || []).push({{ op, idx }});
      }});
      const html = Object.entries(grouped).map(([tag, items]) => `
        <div class="tag-title">${{esc(tag)}}</div>
        ${{items.map(({{op, idx}}) => `
          <div class="op-item ${{idx === selectedIdx ? 'active' : ''}}" onclick="selectOp(${{idx}})">
            <span class="m-badge m-${{esc(op.method)}}">${{esc(op.method)}}</span>
            <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${{esc(op.path)}}</span>
          </div>
        `).join("")}}
      `).join("");
      document.getElementById("navContainer").innerHTML = html || '<div style="color:#64748b;font-size:12px;margin-top:12px;">No matching operations.</div>';
    }}

    function selectOp(idx) {{
      selectedIdx = idx;
      renderNav(document.getElementById("searchInput").value);
      const op = DECK.operations[idx];
      const paramEntries = Object.entries(op.parameters || {{}});
      const mcpPolicyPill = op.mcpTool.policy === "allowed"
        ? '<span class="pill pill-green">MCP: READ-SAFE</span>'
        : '<span class="pill pill-amber">MCP: WRITE-GUARDED</span>';

      const paramsHtml = paramEntries.length ? paramEntries.map(([name, meta]) => `
        <div class="param-row">
          <div><code>${{esc(name)}}</code> ${{meta.required ? '<span style="color:#f87171">*</span>' : ''}}</div>
          <div><span class="pill">${{esc(meta.in)}}</span></div>
          <input data-param="${{esc(name)}}" data-in="${{esc(meta.in)}}" value="${{esc(meta.sample ?? '')}}" />
        </div>
      `).join("") : '<div style="color:#64748b;font-size:12px;">No path/query/header parameters.</div>';

      const bodySection = op.requestSchema ? `
        <div style="margin-top:12px;">
          <div style="font-size:12px;color:#94a3b8;margin-bottom:6px;">Request JSON Payload (${{op.requestRequired ? 'required' : 'optional'}}):</div>
          <textarea id="reqBodyInput">${{esc(JSON.stringify(op.sampleBody, null, 2))}}</textarea>
        </div>
      ` : '';

      document.getElementById("mainDeck").innerHTML = `
        <div class="card">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
            <div style="display:flex;align-items:center;gap:10px;">
              <span class="m-badge m-${{esc(op.method)}}">${{esc(op.method)}}</span>
              <code style="font-size:15px;font-weight:700;">${{esc(op.path)}}</code>
              <span class="pill">${{esc(op.operationId)}}</span>
            </div>
            <div>${{mcpPolicyPill}}</div>
          </div>
          <p style="color:#94a3b8;font-size:13px;margin:10px 0 0;">${{esc(op.summary || op.description)}}</p>
        </div>

        <div class="card">
          <h3>Send Live Mock Request</h3>
          ${{paramsHtml}}
          ${{bodySection}}
          <div class="btn-row">
            <button class="primary" onclick="sendMockRequest(false)">Send Live Mock Request</button>
            <button class="warn" onclick="sendMockRequest(true)">Test 422 Schema Mismatch</button>
          </div>
          <div id="liveRespBox" style="margin-top:14px;"></div>
        </div>

        <div class="card">
          <h3>Generated Policy-Guarded MCP Tool Schema</h3>
          <pre>${{esc(JSON.stringify(op.mcpTool, null, 2))}}</pre>
        </div>

        <div class="card">
          <h3>Resolved OpenAPI Response Contracts</h3>
          <pre>${{esc(JSON.stringify(op.responses, null, 2))}}</pre>
        </div>
      `;
    }}

    function offlineValidate(value, schema, loc, issues) {{
      if (!schema) return;
      if (schema.type === "object" && typeof value === "object" && value !== null && !Array.isArray(value)) {{
        (schema.required || []).forEach(r => {{
          if (!(r in value)) issues.push({{ location: loc + "." + r, rule: "required", message: "Missing required field " + r }});
        }});
        Object.entries(schema.properties || {{}}).forEach(([k, ps]) => {{
          if (k in value) offlineValidate(value[k], ps, loc + "." + k, issues);
        }});
      }} else if (schema.enum && !schema.enum.includes(value)) {{
        issues.push({{ location: loc, rule: "enum", message: "Must be one of " + JSON.stringify(schema.enum) }});
      }} else if (schema.type === "integer" && typeof value !== "number") {{
        issues.push({{ location: loc, rule: "type", message: "Expected integer" }});
      }}
    }}

    async function sendMockRequest(forceInvalid) {{
      const op = DECK.operations[selectedIdx];
      let urlPath = op.path;
      const queryParts = [];
      document.querySelectorAll("[data-param]").forEach(inp => {{
        const name = inp.getAttribute("data-param");
        const pIn = inp.getAttribute("data-in");
        const val = forceInvalid ? "__INVALID_CONTRACT_VALUE__" : inp.value;
        if (pIn === "path") {{
          urlPath = urlPath.replace("{{" + name + "}}", encodeURIComponent(val));
        }} else if (pIn === "query" && val !== "") {{
          queryParts.push(encodeURIComponent(name) + "=" + encodeURIComponent(val));
        }}
      }});
      const fullUrl = queryParts.length ? (urlPath + "?" + queryParts.join("&")) : urlPath;
      let rawBody = null;
      const bodyEl = document.getElementById("reqBodyInput");
      if (bodyEl) {{
        rawBody = forceInvalid ? JSON.stringify({{ __invalid_contract_probe__: true }}) : bodyEl.value;
      }}

      let status = 200;
      let payload = null;
      if (!DECK.standalone) {{
        const res = await fetch("/__deck/request", {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{ method: op.method, url: fullUrl, raw_body: rawBody }})
        }});
        const envelope = await res.json();
        status = envelope.status;
        payload = envelope.body;
        await refreshLogs();
      }} else {{
        const issues = [];
        let parsed = null;
        if (rawBody) {{
          try {{ parsed = JSON.parse(rawBody); }} catch (e) {{ issues.push({{ location: "body", rule: "json", message: e.message }}); }}
          if (parsed && op.requestSchema) offlineValidate(parsed, op.requestSchema, "body", issues);
        }}
        if (forceInvalid && !issues.length) {{
          issues.push({{ location: "query", rule: "contract", message: "Simulated 422 contract mismatch probe." }});
        }}
        if (issues.length) {{
          status = 422;
          payload = {{ error: "ContractValidationError", status: 422, operationId: op.operationId, issues }};
        }} else if (op.method === "GET" && localStore[op.path]) {{
          status = 200;
          payload = localStore[op.path];
        }} else if (op.method === "POST" && localStore[op.path]) {{
          status = 201;
          const item = Object.assign({{}}, (op.responses["201"] || op.responses["200"] || {{}}).sample || {{}}, parsed || {{}});
          localStore[op.path].push(item);
          payload = item;
        }} else {{
          const code = Object.keys(op.responses).find(c => c.startsWith("2")) || "200";
          status = Number(code);
          payload = (op.responses[code] || {{}}).sample;
        }}
        localLogs.unshift({{ method: op.method, path: fullUrl, status, latency_ms: 0.4, validation_issues: issues.length }});
        renderLogs(localLogs);
      }}

      const pillClass = status === 422 ? "pill-amber" : (status >= 400 ? "pill-red" : "pill-green");
      const issuesBanner = (status === 422 && payload && payload.issues)
        ? `<div style="margin:8px 0;color:#fbbf24;font-size:12px;">422 Contract Validation Diagnostics (${{payload.issues.length}} issue(s))</div>`
        : "";
      document.getElementById("liveRespBox").innerHTML = `
        <div><span class="pill ${{pillClass}}">HTTP ${{status}}</span></div>
        ${{issuesBanner}}
        <pre>${{esc(payload === null ? "(204 Empty Body)" : JSON.stringify(payload, null, 2))}}</pre>
      `;
    }}

    function renderLogs(logs) {{
      document.getElementById("logCount").textContent = String(logs.length);
      document.getElementById("logList").innerHTML = logs.map(item => {{
        const cls = item.status === 422 ? "pill-amber" : (item.status >= 400 ? "pill-red" : "pill-green");
        return `
          <div class="log-entry">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <span><strong>${{esc(item.method)}}</strong> ${{esc(item.path)}}</span>
              <span class="pill ${{cls}}">${{item.status}}</span>
            </div>
            <div style="color:#64748b;margin-top:4px;">${{item.latency_ms}} ms ${{item.validation_issues ? '• 422 mismatch' : ''}}</div>
          </div>
        `;
      }}).join("") || '<div style="color:#64748b;font-size:12px;">No requests sent yet.</div>';
    }}

    async function refreshLogs() {{
      if (DECK.standalone) return;
      const res = await fetch("/__deck/logs");
      const data = await res.json();
      renderLogs(data.logs || []);
    }}

    document.getElementById("resetBtn").addEventListener("click", async () => {{
      if (!DECK.standalone) {{
        await fetch("/__deck/reset", {{ method: "POST" }});
        await refreshLogs();
      }} else {{
        Object.assign(localStore, JSON.parse(JSON.stringify(DECK.initialCollections || {{}})));
        localLogs.length = 0;
        renderLogs(localLogs);
      }}
    }});

    document.getElementById("searchInput").addEventListener("input", e => renderNav(e.target.value));
    renderNav();
    if (DECK.operations.length) selectOp(0);
    refreshLogs();
  </script>
</body>
</html>
"""


def create_studio_http_server(
    engine: MockDeckEngine,
    *,
    host: str = "127.0.0.1",
    port: int = 8080,
) -> DeckThreadingHTTPServer:
    """Create a local HTTP server hosting Dark-Mode Studio UI + live `MockDeckEngine` routes."""
    studio_html_bytes = render_studio_html(engine, standalone=False).encode("utf-8")

    class StudioHandler(BaseHTTPRequestHandler):
        def _send_json(self, status: int, data: Any) -> None:
            raw = b"" if data is None else json.dumps(data, indent=2).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            if raw:
                self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlsplit(self.path)
            if parsed.path in ("/", "/__deck", "/__deck/"):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(studio_html_bytes)))
                self.end_headers()
                self.wfile.write(studio_html_bytes)
                return
            if parsed.path == "/__deck/logs":
                self._send_json(200, {"logs": engine.get_logs()})
                return
            if parsed.path == "/__deck/spec.json":
                self._send_json(200, engine.spec)
                return
            self._forward_mock("GET")

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlsplit(self.path)
            content_len = int(self.headers.get("Content-Length", "0") or "0")
            raw_body = self.rfile.read(content_len) if content_len > 0 else b""

            if parsed.path == "/__deck/reset":
                engine.reset()
                self._send_json(200, {"reset": True})
                return
            if parsed.path == "/__deck/request":
                req_data = json.loads(raw_body.decode("utf-8") or "{}")
                resp = engine.handle_request(
                    str(req_data.get("method", "GET")),
                    str(req_data.get("url", "/")),
                    raw_body=req_data.get("raw_body"),
                )
                self._send_json(
                    200,
                    {
                        "status": resp.status,
                        "body": resp.body,
                        "headers": resp.headers,
                        "operation_id": resp.operation_id,
                    },
                )
                return

            mock_resp = engine.handle_request(
                "POST",
                self.path,
                headers={k: v for k, v in self.headers.items()},
                raw_body=raw_body,
            )
            self._send_json(mock_resp.status, mock_resp.body)

        def _forward_mock(self, method: str) -> None:
            content_len = int(self.headers.get("Content-Length", "0") or "0")
            raw_body = self.rfile.read(content_len) if content_len > 0 else b""
            mock_resp = engine.handle_request(
                method,
                self.path,
                headers={k: v for k, v in self.headers.items()},
                raw_body=raw_body,
            )
            self._send_json(mock_resp.status, mock_resp.body)

        def do_PUT(self) -> None:  # noqa: N802
            self._forward_mock("PUT")

        def do_PATCH(self) -> None:  # noqa: N802
            self._forward_mock("PATCH")

        def do_DELETE(self) -> None:  # noqa: N802
            self._forward_mock("DELETE")

        def log_message(self, fmt: str, *args: Any) -> None:
            return

    return DeckThreadingHTTPServer((host, port), StudioHandler)


@contextmanager
def running_studio_server(
    engine: MockDeckEngine,
    *,
    host: str = "127.0.0.1",
    port: int = 0,
) -> Iterator[tuple[DeckThreadingHTTPServer, str]]:
    """Run Studio Flight-Deck on an ephemeral port and clean up deterministically."""
    server = create_studio_http_server(engine, host=host, port=port)
    bound_addr = server.server_address
    raw_host = bound_addr[0]
    host_str = raw_host.decode("ascii") if isinstance(raw_host, bytes) else str(raw_host)
    base_url = f"http://{host_str}:{int(bound_addr[1])}"
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield server, base_url
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3.0)
