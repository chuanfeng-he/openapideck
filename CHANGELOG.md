# Changelog

All notable changes to `openapideck` are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-02-20

### Added

- **Zero-Dependency OpenAPI 3.0 / 3.1 Loader (`spec_loader.py`)**: Native JSON, JSONC, and indentation-subset YAML loader with circular `$ref` cycle protection across `schemas`, `parameters`, and `responses`.
- **Breaking-Change Contract Diff & Hygiene Auditor (`contract_diff.py`, `spec_linter.py`)**: Full `OAS001`–`OAS008` rule suite detecting removed endpoints, newly required inputs, incompatible type/enum/nullable drift, dropped `2xx` fields, tightened auth scopes, missing `operationId`s, unbounded agent inputs, and missing error schemas.
- **Stateful Schema-Aware Local Mock Server (`mock_engine.py`)**: Deterministic JSON synthesis, stateful in-memory CRUD collection persistence (`POST`/`GET`/`PATCH`/`PUT`/`DELETE`), structured `422` contract validation diagnostics, and `--chaos-rate` / `--latency-ms` resilience flags.
- **Zero-Build Dark-Mode Studio Flight-Deck (`studio_server.py`)**: Local `127.0.0.1` interactive API explorer + `--export-html` standalone static HTML bundle with live mock console and MCP schema preview.
- **Policy-Guarded `stdio` MCP Bridge (`mcp_server.py`)**: Exposes `oas_list_operations`, `oas_inspect_operation`, `oas_diff_contracts`, and read-only-by-default dynamic OpenAPI operations with SSRF host/IP validation and auth header redaction.
- **Exporters & CI Action**: Terminal scorecard, Markdown PR comment, JSON, `880x520` dark-glass vector SVG map (`--svg`), and composite GitHub Action (`action.yml`).
