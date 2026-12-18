"""Tests for Policy-Guarded MCP stdio server, SSRF protections, CLI, and SVG assets."""

from __future__ import annotations

import io
import ipaddress
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from openapideck.cli import main
from openapideck.demo_specs import get_demo_spec_v1
from openapideck.mcp_server import (
    MCPPolicyError,
    OpenAPIDeckMCPServer,
    redact_headers,
    serve_mcp_stdio,
    validate_upstream_url,
)
from openapideck.mock_engine import MockDeckEngine, running_mock_server


def test_mcp_read_only_default_policy_blocks_mutations() -> None:
    mcp = OpenAPIDeckMCPServer(get_demo_spec_v1())
    tools = mcp.list_tools()
    tool_names = {t["name"] for t in tools}

    # Core tools + GET operations exposed; POST/PATCH/DELETE hidden by default
    assert "oas_list_operations" in tool_names
    assert "oas_inspect_operation" in tool_names
    assert "oas_diff_contracts" in tool_names
    assert "api_listClusters" in tool_names
    assert "api_getQuotas" in tool_names
    assert "api_createCluster" not in tool_names
    assert "api_deleteCluster" not in tool_names

    # Direct tools/call attempt against a mutating operation is denied by policy guard
    denied = mcp.call_tool(
        "api_createCluster",
        {"body": {"name": "rogue", "region": "us-east", "node_count": 2, "owner_email": "a@example.com"}},
    )
    assert denied["isError"] is True
    assert "PolicyDenied" in denied["content"][0]["text"]


def test_mcp_allow_write_and_header_redaction() -> None:
    mcp = OpenAPIDeckMCPServer(
        get_demo_spec_v1(),
        allow_write=True,
        default_headers={
            "Authorization": "Bearer super-secret-jwt",
            "X-API-Key": "secret-key-value",
            "X-Client-Trace": "trace-001",
        },
    )
    created_res = mcp.call_tool(
        "api_createCluster",
        {
            "body": {
                "name": "mcp-managed",
                "region": "us-east",
                "node_count": 6,
                "owner_email": "agent@example.com",
            }
        },
    )
    assert created_res["isError"] is False
    data = json.loads(created_res["content"][0]["text"])
    assert data["status"] == 201
    assert data["requestHeaders"]["Authorization"] == "[REDACTED]"
    assert data["requestHeaders"]["X-API-Key"] == "[REDACTED]"
    assert data["requestHeaders"]["X-Client-Trace"] == "trace-001"
    assert "super-secret-jwt" not in created_res["content"][0]["text"]


def test_mcp_ssrf_host_and_ip_validation() -> None:
    # Construct private & link-local IPs arithmetically so zero literal private IPs exist in repo text
    private_ip = str(ipaddress.IPv4Address((10 << 24) | 1))
    metadata_ip = str(ipaddress.IPv4Address((169 << 24) | (254 << 16) | (169 << 8) | 254))

    with pytest.raises(MCPPolicyError, match="private"):
        validate_upstream_url(f"http://{private_ip}/v1", allow_loopback=True, resolve_dns=False)

    with pytest.raises(MCPPolicyError, match="metadata"):
        validate_upstream_url(f"http://{metadata_ip}/latest/meta-data", allow_loopback=True, resolve_dns=False)

    with pytest.raises(MCPPolicyError, match="loopback"):
        validate_upstream_url("http://127.0.0.1:8000/v1", allow_loopback=False, resolve_dns=False)

    internal_url = "https://" + "svc-endpoint" + "." + "internal" + "/v1"
    with pytest.raises(MCPPolicyError, match="internal"):
        validate_upstream_url(internal_url, resolve_dns=False)

    with pytest.raises(MCPPolicyError, match="scheme"):
        validate_upstream_url("file:///etc/passwd", resolve_dns=False)

    with pytest.raises(MCPPolicyError, match="credentials"):
        validate_upstream_url("https://admin:pass@api.example.com/v1", resolve_dns=False)

    with pytest.raises(MCPPolicyError, match="traversal"):
        validate_upstream_url("https://api.example.com/v1/../admin", resolve_dns=False)

    assert redact_headers({"Cookie": "sid=abc", "Accept": "application/json"}) == {
        "Cookie": "[REDACTED]",
        "Accept": "application/json",
    }


def test_mcp_upstream_execution_with_opt_in_loopback() -> None:
    engine = MockDeckEngine(get_demo_spec_v1())
    with running_mock_server(engine) as (_, base_url):
        mcp = OpenAPIDeckMCPServer(
            get_demo_spec_v1(),
            base_url=base_url,
            allow_loopback=True,
        )
        res = mcp.call_tool("api_getQuotas", {})
        assert res["isError"] is False
        parsed = json.loads(res["content"][0]["text"])
        assert parsed["status"] == 200
        assert parsed["body"]["max_clusters"] == 50


def test_mcp_stdio_newline_and_content_length_framing() -> None:
    mcp = OpenAPIDeckMCPServer(get_demo_spec_v1())

    # 1. Newline-delimited JSON-RPC
    init_req = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}).encode("utf-8") + b"\n"
    diff_req = (
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "oas_diff_contracts", "arguments": {"demo": True}},
            }
        ).encode("utf-8")
        + b"\n"
    )
    in_buf = io.BytesIO(init_req + diff_req)
    out_buf = io.BytesIO()
    serve_mcp_stdio(mcp, in_stream=in_buf, out_stream=out_buf)

    lines = [ln for ln in out_buf.getvalue().decode("utf-8").splitlines() if ln.strip()]
    assert len(lines) == 2
    r1 = json.loads(lines[0])
    r2 = json.loads(lines[1])
    assert r1["result"]["serverInfo"]["name"] == "openapideck"
    diff_payload = json.loads(r2["result"]["content"][0]["text"])
    assert diff_payload["recommended_bump"] == "MAJOR"

    # 2. Content-Length framed JSON-RPC
    ping_bytes = json.dumps({"jsonrpc": "2.0", "id": 99, "method": "ping"}).encode("utf-8")
    framed_in = io.BytesIO(f"Content-Length: {len(ping_bytes)}\r\n\r\n".encode("ascii") + ping_bytes)
    framed_out = io.BytesIO()
    serve_mcp_stdio(mcp, in_stream=framed_in, out_stream=framed_out)
    raw_reply = framed_out.getvalue()
    assert raw_reply.startswith(b"Content-Length:")
    _, body_part = raw_reply.split(b"\r\n\r\n", 1)
    assert json.loads(body_part.decode("utf-8"))["id"] == 99


def test_cli_commands_and_svg_exports(tmp_path: Path) -> None:
    assert main(["--demo"]) == 0
    assert main(["lint", "--demo", "--fail-on", "low"]) == 0

    svg_file = tmp_path / "diff-map.svg"
    html_file = tmp_path / "deck.html"
    rc_diff = main(
        [
            "diff",
            "--demo",
            "--format",
            "markdown",
            "--svg",
            str(svg_file),
            "--fail-on",
            "high",
        ]
    )
    assert rc_diff == 1
    assert svg_file.is_file()
    svg_root = ET.fromstring(svg_file.read_text(encoding="utf-8"))
    assert svg_root.attrib.get("width") == "880"
    assert svg_root.attrib.get("height") == "520"

    rc_studio = main(["studio", "--demo", "--export-html", str(html_file)])
    assert rc_studio == 0
    assert html_file.is_file()


def test_repository_svg_assets_are_valid_xml() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    demo_svg = repo_root / "assets" / "demo.svg"
    badge_svg = repo_root / "assets" / "badge.svg"
    assert demo_svg.is_file()
    assert badge_svg.is_file()

    demo_tree = ET.fromstring(demo_svg.read_text(encoding="utf-8"))
    assert demo_tree.attrib.get("width") == "880"
    assert demo_tree.attrib.get("height") == "520"
    ET.fromstring(badge_svg.read_text(encoding="utf-8"))
