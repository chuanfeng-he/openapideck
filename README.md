# `openapideck`
[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-chuanfeng-he-openapideck-de1a36db/badge.svg)](https://www.tensorblock.co/mcp/servers/github-chuanfeng-he-openapideck-de1a36db)


<p align="center">
  <img src="assets/badge.svg" alt="openapideck badge" />
</p>

> **Zero-dependency OpenAPI 3.0 / 3.1 Flight-Deck**: Instant Stateful Local Mock REST Server, Breaking-Change Contract Diff Auditor, Dark-Mode Interactive API Explorer & Policy-Guarded `stdio` MCP Bridge.

**[English](README.md) | [简体中文](README.zh-CN.md)**

<p align="center">
  <img src="assets/demo.svg" alt="openapideck Dark-Mode Flight-Deck Overview" width="880" />
</p>

---

## Why `openapideck`?

Modern API teams and AI coding agents regularly juggle four heavy, fragmented Node/JVM/Docker toolchains just to ship one OpenAPI spec: a mock server that forgets `POST`ed items on the next `GET`, a brittle Swagger UI bundle, a separate breaking-change linter in CI, and an unguarded OpenAPI-to-MCP wrapper that exposes `DELETE` endpoints directly to LLMs.

**`openapideck`** (`oasdeck`) unifies all four workflows in a **single, 100% pure-Python (`>=3.10`) package with zero external runtime dependencies**:

1. **Stateful Schema-Aware Local Mock Server (`openapideck mock`)** — Deterministically synthesizes realistic payloads (`uuid`, `email`, `date-time`, `uri`, `enum`, numeric bounds, semantic field names), persists full in-memory CRUD collections (`POST` -> `GET` -> `PATCH`/`PUT` -> `DELETE`), validates incoming requests with structured **`422` contract mismatch diagnostics**, and injects `--chaos-rate` / `--latency-ms` faults to test frontend and AI agent retry resilience.
2. **Breaking-Change Contract Diff & Hygiene Auditor (`openapideck diff` / `openapideck lint`)** — Catches 8 critical contract regressions and AI-agent safety hazards (`OAS001`–`OAS008`), computes a `0–100` Readiness Score & recommended SemVer bump (`MAJOR` / `MINOR` / `PATCH`), and exports Terminal, JSON, Markdown PR comments, or `880x520` dark-glass vector SVGs.
3. **Zero-Build Dark-Mode Studio Flight-Deck (`openapideck studio`)** — Fast, offline-ready dark-glass alternative to heavy Swagger UI served on `127.0.0.1` (or exported as a single serverless `--export-html deck.html` file!) with **"Send Live Mock Request"**, `422` validation badges, live request logs, and MCP tool schema previews.
4. **Policy-Guarded `stdio` MCP Bridge (`openapideck mcp`)** — Bridges any OpenAPI 3.0 / 3.1 contract into Claude Code, Cursor, Codex, or custom MCP clients with **read-only (`GET`) defaults**, **SSRF host/IP protection**, and automatic **authentication header redaction**.

---

## Quickstart

### Install

```bash
pip install openapideck
```

Or run instantly without installing via `uvx`:

```bash
uvx openapideck --demo
```

### Try Every Flight-Deck Mode Out of the Box (`--demo`)

`openapideck` ships with the built-in **Acme Cloud Fleet API (`v1.0` & `v2.0`)** so you can explore every capability in seconds:

```bash
# 1. Audit v1.0 hygiene (100/100 A+) and diff v1.0 -> v2.0 breaking changes (OAS001-OAS008)
openapideck --demo

# 2. Export a Markdown PR comment & 880x520 vector SVG contract map
openapideck diff --demo --format markdown --svg fleet-diff.svg

# 3. Launch the Stateful CRUD Mock REST Server with 50ms latency & 10% chaos faults
openapideck mock --demo --port 8000 --latency-ms 50 --chaos-rate 0.1

# 4. Launch the Dark-Mode Interactive API Explorer & Live Mock Flight-Deck
openapideck studio --demo --port 8080

# 5. Export a zero-server standalone interactive HTML explorer
openapideck studio --demo --export-html deck.html
```

---

## Contract Diff & Agent-Safety Rule Catalog (`OAS001`–`OAS008`)

Run `openapideck diff old_openapi.yaml new_openapi.yaml --fail-on high` in CI to block accidental breaking changes before merge:

| Rule | Severity | Category | What It Detects |
| :--- | :--- | :--- | :--- |
| `OAS001` | **CRITICAL** | Breaking | Removed documented HTTP endpoint path or HTTP method. |
| `OAS002` | **CRITICAL** | Breaking | Newly added `required` query/header/path parameter, newly mandatory `requestBody`, or newly `required` JSON request property. |
| `OAS003` | **HIGH** | Breaking | Incompatible request/response type drift (e.g. `integer` -> `string`), narrowed request `enum`, or response field widened to `nullable`. |
| `OAS004` | **HIGH** | Breaking | Removed documented `2xx` success status code, dropped `2xx` response property, or `required` response property downgraded to optional. |
| `OAS005` | **MEDIUM** | Breaking | Authentication scheme added to a previously public endpoint (`security: []`) or OAuth2/OIDC required scopes tightened. |
| `OAS006` | **LOW** | Hygiene | Missing or duplicate `operationId` (degrades SDK and MCP tool naming determinism). |
| `OAS007` | **MEDIUM** | Agent Safety | Unconstrained `string` (missing `maxLength`/`enum`) or `array` (missing `maxItems`) request inputs susceptible to payload/token amplification. |
| `OAS008` | **LOW** | Hygiene | Undocumented `4xx`/`5xx`/`default` structured JSON error response schema. |

---

## Stateful CRUD Mock Server & `422` Contract Guard

Unlike static example servers, `openapideck mock openapi.yaml` maintains an in-memory collection store per resource while validating every parameter and JSON request payload against your resolved OpenAPI schema:

```bash
# Start mock server on 127.0.0.1:8000
openapideck mock --demo --port 8000

# Create a cluster (persisted in collection store -> 201 Created)
curl -s -X POST http://127.0.0.1:8000/clusters \
  -H "Content-Type: application/json" \
  -d '{"name":"eu-infer-01","region":"eu-west","node_count":8,"owner_email":"sre@example.com"}'

# Fetch filtered collection -> includes your newly POSTed cluster!
curl -s "http://127.0.0.1:8000/clusters?region=eu-west"

# Send an invalid enum or wrong type -> returns structured 422 diagnostics!
curl -s -X POST http://127.0.0.1:8000/clusters \
  -H "Content-Type: application/json" \
  -d '{"name":"bad","region":"mars-north","node_count":"eight","owner_email":"invalid"}'
```

---

## Policy-Guarded `stdio` MCP Server

Connect AI coding agents safely to any OpenAPI specification. By default, `openapideck mcp` enforces **read-only `GET` execution**, blocks **SSRF** against private/loopback/metadata IPs, and scrubs auth headers:

```json
{
  "mcpServers": {
    "openapideck": {
      "command": "openapideck",
      "args": ["mcp", "--spec", "openapi.yaml", "--allow-methods", "GET"]
    }
  }
}
```

Exposed MCP tools:
- `oas_list_operations` — Browse endpoints, tags, summaries, and read/write policy flags.
- `oas_inspect_operation` — Inspect full resolved JSON Schemas and synthesized sample payloads.
- `oas_diff_contracts` — Audit candidate OpenAPI changes for `OAS001`–`OAS008` regressions directly from an agent session.
- `api_<operationId>` — Dynamically generated, schema-typed tools for operations permitted by `--allow-methods` (defaults strictly to `GET` unless `--allow-write` is explicitly enabled).

---

## GitHub Action (`action.yml`)

Gate Pull Requests automatically on breaking OpenAPI contract regressions:

```yaml
- name: OpenAPIDeck Contract Diff Gate
  uses: chuanfeng-he/openapideck@v0.1.0
  with:
    old_spec: specs/openapi-v1.yaml
    new_spec: specs/openapi-v2.yaml
    fail_on: high
    format: markdown
    svg_output: artifacts/contract-diff.svg
```

---

## Python API

```python
from openapideck import MockDeckEngine, diff_specs, get_demo_spec_v1, get_demo_spec_v2

report = diff_specs(get_demo_spec_v1(), get_demo_spec_v2())
print(report.score, report.grade, report.recommended_bump)  # e.g. 0 F MAJOR

engine = MockDeckEngine(get_demo_spec_v1())
created = engine.handle_request(
    "POST",
    "/clusters",
    body={"name": "gpu-east", "region": "us-east", "node_count": 4, "owner_email": "ops@example.com"},
)
assert created.status == 201
```

---

## License

MIT License — see [LICENSE](LICENSE).
