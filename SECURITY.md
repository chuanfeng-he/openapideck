# Security Policy

## Supported Versions

| Version | Supported |
| :--- | :--- |
| `0.1.x` | Yes |

## Security Architecture & Default Guardrails

`openapideck` is designed from the ground up for safe local development, CI contract gating, and AI agent tool execution:

1. **Read-Only Default MCP Policy (`openapideck mcp`)**:
   - By default, `OpenAPIDeckMCPServer` exposes and executes **only safe `GET` operations** (`--allow-methods GET`).
   - Mutating HTTP methods (`POST`, `PUT`, `PATCH`, `DELETE`) are omitted from dynamic MCP tool listings and actively blocked at `tools/call` dispatch unless `--allow-write` or an explicit `--allow-methods` allowlist is configured by the operator.

2. **Server-Side Request Forgery (SSRF) Protection**:
   - When `--base-url` is configured on `openapideck mcp`, all upstream URLs and DNS-resolved target IP addresses are validated via Python's `ipaddress` module before opening a socket:
     - **Blocked unconditionally**: Link-local / cloud instance metadata ranges, unspecified addresses, multicast, reserved ranges, embedded URL credentials, non-HTTP(S) schemes, path traversal segments (`..`), and internal `.local` / `.internal` hostnames.
     - **Blocked by default**: Private network ranges and loopback addresses (`localhost` / `127.0.0.1` / `::1`), with loopback permitted solely when `--allow-loopback` is explicitly passed for local development.

3. **Authentication & Secret Header Redaction**:
   - Headers matching `Authorization`, `Cookie`, `Set-Cookie`, `X-API-Key`, or containing `token`, `secret`, or `password` are automatically scrubbed to `"[REDACTED]"` in all MCP tool responses and diagnostic metadata.

4. **Cycle-Bounded `$ref` Resolution & Local Loopback Binding**:
   - `resolve_spec` tracks active JSON Pointer traversal stacks to neutralize recursive `$ref` cycles without stack exhaustion.
   - `openapideck mock` and `openapideck studio` bind exclusively to `127.0.0.1` by default and render zero external CDN scripts.

## Reporting a Vulnerability

Please report suspected security vulnerabilities privately via [GitHub Security Advisories](https://github.com/chuanfeng-he/openapideck/security/advisories/new) rather than opening a public issue. You can expect an initial acknowledgment within 72 hours.
