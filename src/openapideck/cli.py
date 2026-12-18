"""Command-line interface for `openapideck` (`oasdeck`)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from openapideck import __version__
from openapideck.config import load_deck_config
from openapideck.contract_diff import diff_specs
from openapideck.demo_specs import get_demo_spec_v1, get_demo_spec_v2
from openapideck.exporters import (
    format_json_report,
    format_markdown_report,
    format_terminal_report,
    render_deck_svg,
)
from openapideck.mcp_server import OpenAPIDeckMCPServer, serve_mcp_stdio
from openapideck.mock_engine import MockDeckEngine, create_mock_http_server
from openapideck.models import DiffReport, Severity
from openapideck.spec_linter import lint_spec
from openapideck.spec_loader import SpecLoadError, load_spec
from openapideck.studio_server import create_studio_http_server, render_studio_html


def _parse_fail_on(raw: str | None) -> Severity | None:
    if raw is None or raw.lower() in ("none", "off", "never"):
        return None
    return Severity(raw.lower())


def _emit_report(
    report: DiffReport,
    spec_for_svg: dict[str, Any],
    *,
    fmt: str,
    svg_path: str | None,
    is_diff: bool,
) -> None:
    if fmt == "json":
        print(format_json_report(report))
    elif fmt == "markdown":
        print(format_markdown_report(report, is_diff=is_diff))
    else:
        print(format_terminal_report(report, is_diff=is_diff))

    if svg_path:
        out_file = Path(svg_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(render_deck_svg(spec_for_svg, report), encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="openapideck",
        description=(
            "Zero-dependency OpenAPI 3.0 / 3.1 Flight-Deck: Stateful Local Mock Server, "
            "Breaking-Change Contract Diff Auditor, Dark-Mode API Explorer & Policy-Guarded MCP Bridge."
        ),
    )
    parser.add_argument("-V", "--version", action="version", version=f"openapideck {__version__}")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run built-in Acme Cloud Fleet API v1.0 / v2.0 Flight-Deck showcase.",
    )

    sub = parser.add_subparsers(dest="command")

    # lint
    p_lint = sub.add_parser("lint", help="Audit an OpenAPI 3.0/3.1 contract for spec hygiene & agent safety.")
    p_lint.add_argument("spec", nargs="?", help="Path to OpenAPI JSON/JSONC/YAML file.")
    p_lint.add_argument("--demo", action="store_true", help="Lint built-in Acme Cloud Fleet v1.0 demo spec.")
    p_lint.add_argument("--format", choices=["text", "json", "markdown"], default="text")
    p_lint.add_argument("--svg", help="Write 880x520 dark-glass SVG contract map to file.")
    p_lint.add_argument(
        "--fail-on",
        choices=["critical", "high", "medium", "low", "none"],
        default=None,
        help="Exit with code 1 if findings at or above severity are detected.",
    )

    # diff
    p_diff = sub.add_parser(
        "diff",
        help="Detect breaking API contract changes (OAS001-OAS005) and hygiene regressions (OAS006-OAS008).",
    )
    p_diff.add_argument("old_spec", nargs="?", help="Baseline OpenAPI JSON/JSONC/YAML file.")
    p_diff.add_argument("new_spec", nargs="?", help="Candidate OpenAPI JSON/JSONC/YAML file.")
    p_diff.add_argument(
        "--demo",
        action="store_true",
        help="Compare built-in Acme Cloud Fleet API v1.0 -> v2.0.",
    )
    p_diff.add_argument("--format", choices=["text", "json", "markdown"], default="text")
    p_diff.add_argument("--svg", help="Write 880x520 dark-glass SVG diff scorecard to file.")
    p_diff.add_argument("--no-hygiene", action="store_true", help="Skip OAS006-OAS008 hygiene rules.")
    p_diff.add_argument(
        "--fail-on",
        choices=["critical", "high", "medium", "low", "none"],
        default=None,
        help="Exit with code 1 if findings at or above severity are detected.",
    )

    # mock
    p_mock = sub.add_parser("mock", help="Start Stateful Schema-Aware Local Mock REST Server.")
    p_mock.add_argument("spec", nargs="?", help="Path to OpenAPI JSON/JSONC/YAML file.")
    p_mock.add_argument("--demo", action="store_true", help="Serve built-in Acme Cloud Fleet v1.0 API.")
    p_mock.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1).")
    p_mock.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000).")
    p_mock.add_argument(
        "--chaos-rate",
        type=float,
        default=None,
        help="Probability (0.0-1.0) of injecting 503 Chaos faults for retry testing.",
    )
    p_mock.add_argument(
        "--latency-ms",
        type=int,
        default=None,
        help="Simulated response latency in milliseconds.",
    )

    # studio
    p_studio = sub.add_parser(
        "studio",
        help="Launch Dark-Mode Interactive API Explorer & Live Mock Flight-Deck (or export static HTML).",
    )
    p_studio.add_argument("spec", nargs="?", help="Path to OpenAPI JSON/JSONC/YAML file.")
    p_studio.add_argument("--demo", action="store_true", help="Explore built-in Acme Cloud Fleet v1.0 API.")
    p_studio.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1).")
    p_studio.add_argument("--port", type=int, default=8080, help="Bind port (default: 8080).")
    p_studio.add_argument(
        "--export-html",
        help="Export standalone zero-server interactive HTML explorer to file and exit.",
    )
    p_studio.add_argument("--chaos-rate", type=float, default=0.0)
    p_studio.add_argument("--latency-ms", type=int, default=0)

    # mcp
    p_mcp = sub.add_parser("mcp", help="Start Policy-Guarded OpenAPI-to-MCP stdio server.")
    p_mcp.add_argument("--spec", help="Path to OpenAPI JSON/JSONC/YAML file.")
    p_mcp.add_argument("--demo", action="store_true", help="Expose built-in Acme Cloud Fleet v1.0 API.")
    p_mcp.add_argument(
        "--allow-methods",
        default=None,
        help="Comma-separated allowed HTTP methods (default: GET).",
    )
    p_mcp.add_argument(
        "--allow-write",
        action="store_true",
        help="Explicitly permit mutating POST/PUT/PATCH/DELETE MCP tools.",
    )
    p_mcp.add_argument("--base-url", default=None, help="Upstream REST base URL (SSRF-guarded).")
    p_mcp.add_argument(
        "--allow-loopback",
        action="store_true",
        help="Allow loopback upstream targets for local development.",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    cfg = load_deck_config()

    try:
        if args.command is None:
            if args.demo:
                v1 = get_demo_spec_v1()
                v2 = get_demo_spec_v2()
                clean_report = lint_spec(v1)
                diff_report = diff_specs(v1, v2)
                print(format_terminal_report(clean_report, is_diff=False))
                print()
                print(format_terminal_report(diff_report, is_diff=True))
                return 0
            parser.print_help()
            return 0

        if args.command == "lint":
            if not args.demo and not args.spec:
                parser.error("Provide a SPEC file path or `--demo`.")
            source: Any = get_demo_spec_v1() if args.demo else Path(args.spec)
            spec = load_spec(source, resolve_refs=True)
            report = lint_spec(spec, ignore_rules=cfg.ignore_rules)
            _emit_report(report, spec, fmt=args.format, svg_path=args.svg, is_diff=False)
            threshold = _parse_fail_on(args.fail_on if args.fail_on is not None else cfg.fail_on)
            return 1 if report.should_fail(threshold) else 0

        if args.command == "diff":
            if args.demo:
                old_src: Any = get_demo_spec_v1()
                new_src: Any = get_demo_spec_v2()
            else:
                if not args.old_spec or not args.new_spec:
                    parser.error("Provide `OLD_SPEC NEW_SPEC` paths or `--demo`.")
                old_src = Path(args.old_spec)
                new_src = Path(args.new_spec)
            new_resolved = load_spec(new_src, resolve_refs=True)
            report = diff_specs(
                old_src,
                new_resolved,
                include_hygiene=not args.no_hygiene,
                ignore_rules=cfg.ignore_rules,
            )
            _emit_report(report, new_resolved, fmt=args.format, svg_path=args.svg, is_diff=True)
            threshold = _parse_fail_on(args.fail_on if args.fail_on is not None else cfg.fail_on)
            return 1 if report.should_fail(threshold) else 0

        if args.command == "mock":
            if not args.demo and not args.spec:
                parser.error("Provide a SPEC file path or `--demo`.")
            source = get_demo_spec_v1() if args.demo else Path(args.spec)
            chaos = args.chaos_rate if args.chaos_rate is not None else cfg.chaos_rate
            latency = args.latency_ms if args.latency_ms is not None else cfg.latency_ms
            engine = MockDeckEngine(source, chaos_rate=chaos, latency_ms=latency)
            server = create_mock_http_server(engine, host=args.host, port=args.port)
            actual_port = int(server.server_address[1])
            print(
                f"OpenAPIDeck Stateful Mock Server listening on http://{args.host}:{actual_port} "
                f"({len(engine.operations)} operations, chaos={engine.chaos_rate}, latency={engine.latency_ms}ms)"
            )
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
            return 0

        if args.command == "studio":
            if not args.demo and not args.spec:
                parser.error("Provide a SPEC file path or `--demo`.")
            source = get_demo_spec_v1() if args.demo else Path(args.spec)
            engine = MockDeckEngine(
                source, chaos_rate=args.chaos_rate, latency_ms=args.latency_ms
            )
            if args.export_html:
                out_html = Path(args.export_html)
                out_html.parent.mkdir(parents=True, exist_ok=True)
                out_html.write_text(
                    render_studio_html(engine, standalone=True), encoding="utf-8"
                )
                print(f"Exported standalone OpenAPIDeck Studio HTML -> {out_html}")
                return 0

            server = create_studio_http_server(engine, host=args.host, port=args.port)
            actual_port = int(server.server_address[1])
            print(
                f"OpenAPIDeck Studio Flight-Deck live at http://{args.host}:{actual_port}"
            )
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
            return 0

        if args.command == "mcp":
            if not args.demo and not args.spec:
                parser.error("Provide `--spec SPEC` or `--demo`.")
            source = get_demo_spec_v1() if args.demo else Path(args.spec)
            methods_set: set[str] | None = None
            if args.allow_methods:
                methods_set = {
                    m.strip().upper() for m in str(args.allow_methods).split(",") if m.strip()
                }
            elif not args.allow_write:
                methods_set = set(cfg.allow_methods)

            mcp_srv = OpenAPIDeckMCPServer(
                source,
                allow_methods=methods_set,
                allow_write=bool(args.allow_write),
                base_url=args.base_url,
                allow_loopback=bool(args.allow_loopback),
            )
            serve_mcp_stdio(mcp_srv)
            return 0

    except SpecLoadError as exc:
        print(f"OpenAPIDeck error: {exc}", file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
