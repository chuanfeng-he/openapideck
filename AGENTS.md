# AGENTS.md — openapideck

Canonical engineering instructions for AI coding agents (OpenAI Codex, Claude Code, Cursor, GitHub Copilot, Gemini).

## Project Overview

`openapideck` is a zero-dependency Python (`>=3.10`) OpenAPI 3.0 / 3.1 Flight-Deck combining four core capabilities:

1. **Cycle-Safe OpenAPI Loader (`src/openapideck/spec_loader.py`)**: Parses JSON, JSONC, and indentation-subset YAML specs with circular `$ref` cycle protection.
2. **Breaking-Change Contract Diff & Hygiene Auditor (`src/openapideck/contract_diff.py`, `src/openapideck/spec_linter.py`)**: Enforces rules `OAS001`–`OAS008` across endpoint removals, required inputs, type/nullable/enum compatibility, response field drops, auth tightening, and agent input bounds.
3. **Stateful Schema-Aware Local Mock Server (`src/openapideck/mock_engine.py`, `src/openapideck/studio_server.py`)**: Synthesizes deterministic payloads, tracks in-memory CRUD collections, returns `422` contract diagnostics, simulates chaos/latency, and serves a zero-CDN dark-mode explorer.
4. **Policy-Guarded `stdio` MCP Bridge (`src/openapideck/mcp_server.py`)**: Exposes OpenAPI operations over JSON-RPC 2.0 with read-only `GET` defaults, SSRF host/IP validation, and auth header redaction.

## Verified Directory Layout

- `src/openapideck/` — Core library, loader, diff auditor, stateful mock engine, Studio UI, MCP server, exporters, and CLI (`src/openapideck/cli.py`).
- `tests/` — Deterministic `pytest` unit, HTTP integration, Studio export, and MCP policy test suite.
- `assets/` — Dark-glass Flight-Deck showcase (`assets/demo.svg`) and readiness badge (`assets/badge.svg`).
- `action.yml` and `pyproject.toml` — Reusable GitHub Action contract gate and zero-dependency package configuration.

## Verification Commands

```bash
pytest -v
ruff check src tests
mypy --strict --python-version 3.10 -p openapideck
```

## Mandatory Guardrails

- **Zero Runtime Dependencies on Python 3.11+**: Use only the Python standard library (`tomli` backport permitted solely on Python `<3.11`).
- **Policy-Guarded MCP Defaults**: Keep MCP execution read-only (`GET`) by default, block SSRF to private/loopback/link-local targets unless explicitly opted into loopback dev mode, and redact authentication headers.
- **Strict Privacy Hygiene**: Never embed local workstation paths, OS usernames, internal hostnames, private LAN IPs, or personal email addresses in code, tests, fixtures, SVGs, or docs.
