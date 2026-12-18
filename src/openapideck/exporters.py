"""Terminal, Markdown PR comment, JSON, and 880x520 dark-glass vector SVG exporters."""

from __future__ import annotations

import json
from typing import Any
from xml.sax.saxutils import escape

from openapideck.models import DiffReport, Severity
from openapideck.spec_loader import extract_operations

_METHOD_COLORS: dict[str, str] = {
    "GET": "#38bdf8",
    "POST": "#34d399",
    "PUT": "#fbbf24",
    "PATCH": "#f59e0b",
    "DELETE": "#f87171",
    "OPTIONS": "#a78bfa",
    "HEAD": "#94a3b8",
}

_SEVERITY_COLORS: dict[Severity, str] = {
    Severity.CRITICAL: "#ef4444",
    Severity.HIGH: "#f97316",
    Severity.MEDIUM: "#eab308",
    Severity.LOW: "#38bdf8",
}


def format_terminal_report(report: DiffReport, *, is_diff: bool = True) -> str:
    """Format a human-readable scorecard for `openapideck diff` or `openapideck lint`."""
    lines: list[str] = []
    if is_diff:
        header = (
            f"OpenAPIDeck Contract Audit: {report.old_title} ({report.old_version}) "
            f"-> {report.new_title} ({report.new_version})"
        )
    else:
        header = f"OpenAPIDeck Spec Hygiene Audit: {report.new_title} ({report.new_version})"

    lines.append("=" * len(header))
    lines.append(header)
    lines.append("=" * len(header))
    lines.append(
        f"Score: {report.score}/100 ({report.grade}) | "
        f"Operations: {report.total_operations} | "
        f"Breaking: {report.breaking_count} | "
        f"Hygiene Warnings: {report.hygiene_count}"
    )
    if is_diff:
        lines.append(
            f"Recommended SemVer Bump: {report.recommended_bump} | "
            f"Added Endpoints: {len(report.added_operations)} | "
            f"Removed Endpoints: {len(report.removed_operations)}"
        )
    lines.append("-" * min(88, max(48, len(header))))

    if not report.findings:
        lines.append("PASS: 0 contract breaking changes or spec hygiene issues detected.")
        return "\n".join(lines)

    for finding in report.findings:
        kind = "BREAKING" if finding.breaking else "HYGIENE"
        lines.append(
            f"[{finding.rule_id}] [{finding.severity.value.upper()}] ({kind}) "
            f"{finding.method} {finding.path} @ {finding.location}"
        )
        lines.append(f"  Issue: {finding.message}")
        lines.append(f"  Fix  : {finding.remediation}")
    return "\n".join(lines)


def format_markdown_report(report: DiffReport, *, is_diff: bool = True) -> str:
    """Format a GitHub Pull Request comment Markdown report."""
    mode = "Contract Evolution Diff" if is_diff else "Spec Hygiene & Agent-Safety Audit"
    lines: list[str] = [
        f"## OpenAPIDeck {mode}",
        "",
        f"- **Contract**: `{report.old_title} {report.old_version}` -> `{report.new_title} {report.new_version}`"
        if is_diff
        else f"- **Contract**: `{report.new_title} {report.new_version}`",
        f"- **Compatibility Score**: **{report.score}/100 ({report.grade})**",
        f"- **Breaking Changes**: `{report.breaking_count}` | **Hygiene Warnings**: `{report.hygiene_count}`",
    ]
    if is_diff:
        lines.append(f"- **Recommended SemVer Bump**: `{report.recommended_bump}`")
    lines.append("")

    if not report.findings:
        lines.append("> **PASS**: Zero breaking changes or contract hygiene findings detected.")
        return "\n".join(lines)

    lines.extend(
        [
            "| Rule | Severity | Kind | Endpoint | Location | Details |",
            "| :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
    )
    for item in report.findings:
        kind = "Breaking" if item.breaking else "Hygiene"
        msg = item.message.replace("|", "\\|")
        lines.append(
            f"| `{item.rule_id}` | **{item.severity.value.upper()}** | {kind} | "
            f"`{item.method} {item.path}` | `{item.location}` | {msg} |"
        )
    return "\n".join(lines)


def format_json_report(report: DiffReport) -> str:
    """Serialize `DiffReport` to deterministic indented JSON."""
    return json.dumps(report.to_dict(), indent=2)


def _truncate(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return text[: max(1, max_chars - 1)] + "…"


def render_deck_svg(spec: dict[str, Any], report: DiffReport) -> str:
    """Render an 880x520 dark-glass vector SVG API Contract & Endpoint Map."""
    ops = extract_operations(spec)
    score_color = (
        "#10b981"
        if report.score >= 90
        else ("#f59e0b" if report.score >= 65 else "#ef4444")
    )
    title = escape(_truncate(f"{report.new_title} v{report.new_version}", 42))
    subtitle = escape(
        f"Operations: {len(ops)}  •  Breaking: {report.breaking_count}  •  "
        f"Hygiene: {report.hygiene_count}  •  SemVer: {report.recommended_bump}"
    )

    svg_parts: list[str] = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 880 520" width="880" height="520" role="img" aria-label="OpenAPIDeck Contract Map">',
        "  <defs>",
        '    <linearGradient id="bgGrad" x1="0%" y1="0%" x2="100%" y2="100%">',
        '      <stop offset="0%" stop-color="#090d16"/>',
        '      <stop offset="100%" stop-color="#111827"/>',
        "    </linearGradient>",
        '    <linearGradient id="panelGrad" x1="0%" y1="0%" x2="0%" y2="100%">',
        '      <stop offset="0%" stop-color="#162032"/>',
        '      <stop offset="100%" stop-color="#0f172a"/>',
        "    </linearGradient>",
        "  </defs>",
        '  <rect width="880" height="520" rx="14" fill="url(#bgGrad)" stroke="#1e293b" stroke-width="1.5"/>',
        # Top window chrome
        '  <rect x="1" y="1" width="878" height="72" rx="13" fill="#0d1322"/>',
        '  <line x1="0" y1="73" x2="880" y2="73" stroke="#1e293b" stroke-width="1"/>',
        '  <circle cx="26" cy="24" r="5.5" fill="#ef4444"/>',
        '  <circle cx="44" cy="24" r="5.5" fill="#f59e0b"/>',
        '  <circle cx="62" cy="24" r="5.5" fill="#10b981"/>',
        f'  <text x="84" y="29" fill="#f8fafc" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="15" font-weight="700">openapideck // {title}</text>',
        f'  <text x="84" y="53" fill="#94a3b8" font-family="system-ui, -apple-system, sans-serif" font-size="12">{subtitle}</text>',
        # Score pill
        f'  <rect x="708" y="18" width="150" height="38" rx="9" fill="#0b1120" stroke="{score_color}" stroke-width="1.5"/>',
        f'  <text x="783" y="42" text-anchor="middle" fill="{score_color}" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="14" font-weight="700">{report.score}/100 ({escape(report.grade)})</text>',
        # Left panel: Endpoint & MCP Policy Map
        '  <rect x="20" y="90" width="415" height="410" rx="10" fill="url(#panelGrad)" stroke="#1e293b" stroke-width="1"/>',
        '  <text x="36" y="116" fill="#e2e8f0" font-family="system-ui, -apple-system, sans-serif" font-size="13" font-weight="700">ENDPOINT &amp; MCP POLICY MAP</text>',
        '  <line x1="20" y1="128" x2="435" y2="128" stroke="#1e293b" stroke-width="1"/>',
    ]

    y = 152
    for op in ops[:9]:
        m_color = _METHOD_COLORS.get(op.method, "#94a3b8")
        mcp_tag = "MCP:READ" if op.method == "GET" else "GUARD"
        mcp_color = "#10b981" if op.method == "GET" else "#64748b"
        path_txt = escape(_truncate(op.path, 26))
        op_id_txt = escape(_truncate(op.operation_id, 18))
        svg_parts.extend(
            [
                f'  <rect x="34" y="{y - 14}" width="54" height="20" rx="4" fill="#0b1120" stroke="{m_color}" stroke-width="1"/>',
                f'  <text x="61" y="{y}" text-anchor="middle" fill="{m_color}" font-family="ui-monospace, monospace" font-size="10" font-weight="700">{escape(op.method)}</text>',
                f'  <text x="98" y="{y}" fill="#f1f5f9" font-family="ui-monospace, monospace" font-size="11.5">{path_txt}</text>',
                f'  <text x="292" y="{y}" fill="#64748b" font-family="ui-monospace, monospace" font-size="10">{op_id_txt}</text>',
                f'  <text x="422" y="{y}" text-anchor="end" fill="{mcp_color}" font-family="ui-monospace, monospace" font-size="9.5" font-weight="700">{mcp_tag}</text>',
            ]
        )
        y += 38

    # Right panel: Contract Diff & Safety Audit
    svg_parts.extend(
        [
            '  <rect x="450" y="90" width="410" height="410" rx="10" fill="url(#panelGrad)" stroke="#1e293b" stroke-width="1"/>',
            '  <text x="466" y="116" fill="#e2e8f0" font-family="system-ui, -apple-system, sans-serif" font-size="13" font-weight="700">CONTRACT DIFF &amp; HYGIENE AUDIT</text>',
            '  <line x1="450" y1="128" x2="860" y2="128" stroke="#1e293b" stroke-width="1"/>',
        ]
    )

    if not report.findings:
        svg_parts.extend(
            [
                '  <rect x="472" y="160" width="366" height="92" rx="8" fill="#06281e" stroke="#10b981" stroke-width="1.2"/>',
                '  <text x="655" y="198" text-anchor="middle" fill="#34d399" font-family="ui-monospace, monospace" font-size="14" font-weight="700">100% CONTRACT VERIFIED (A+)</text>',
                '  <text x="655" y="224" text-anchor="middle" fill="#a7f3d0" font-family="system-ui, sans-serif" font-size="12">0 breaking changes • Bounded agent inputs • Read-safe MCP</text>',
            ]
        )
    else:
        fy = 154
        for finding in report.findings[:7]:
            sev_color = _SEVERITY_COLORS[finding.severity]
            head_txt = escape(
                _truncate(f"{finding.rule_id} • {finding.method} {finding.path}", 44)
            )
            msg_txt = escape(_truncate(finding.message, 54))
            svg_parts.extend(
                [
                    f'  <rect x="464" y="{fy - 14}" width="382" height="44" rx="6" fill="#0b1120" stroke="#1e293b" stroke-width="1"/>',
                    f'  <rect x="464" y="{fy - 14}" width="4" height="44" rx="2" fill="{sev_color}"/>',
                    f'  <text x="478" y="{fy + 2}" fill="{sev_color}" font-family="ui-monospace, monospace" font-size="11" font-weight="700">{head_txt}</text>',
                    f'  <text x="478" y="{fy + 20}" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="10.5">{msg_txt}</text>',
                ]
            )
            fy += 50

    svg_parts.append("</svg>\n")
    return "\n".join(svg_parts)


def render_badge_svg(
    label: str = "openapideck",
    status: str = "OpenAPI 3.1 | 100/100 A+",
    color: str = "#10b981",
) -> str:
    """Render a compact shields-style vector SVG status badge."""
    safe_label = escape(label)
    safe_status = escape(status)
    left_w = max(72, len(label) * 7 + 18)
    right_w = max(110, len(status) * 7 + 18)
    total_w = left_w + right_w
    return "\n".join(
        [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_w}" height="20" role="img" aria-label="{safe_label}: {safe_status}">',
            '  <linearGradient id="s" x2="0" y2="100%">',
            '    <stop offset="0" stop-color="#bbb" stop-opacity=".1"/>',
            '    <stop offset="1" stop-opacity=".1"/>',
            "  </linearGradient>",
            f'  <clipPath id="r"><rect width="{total_w}" height="20" rx="3" fill="#fff"/></clipPath>',
            '  <g clip-path="url(#r)">',
            f'    <rect width="{left_w}" height="20" fill="#1e293b"/>',
            f'    <rect x="{left_w}" width="{right_w}" height="20" fill="{escape(color)}"/>',
            f'    <rect width="{total_w}" height="20" fill="url(#s)"/>',
            "  </g>",
            '  <g fill="#fff" text-anchor="middle" font-family="Verdana,Geneva,DejaVu Sans,sans-serif" text-rendering="geometricPrecision" font-size="11">',
            f'    <text x="{left_w / 2:.1f}" y="14">{safe_label}</text>',
            f'    <text x="{left_w + right_w / 2:.1f}" y="14" font-weight="bold">{safe_status}</text>',
            "  </g>",
            "</svg>\n",
        ]
    )
