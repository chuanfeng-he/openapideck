"""Tests for TOML configuration, envelope collection responses, PUT/404/405 routes, and exporters."""

from __future__ import annotations

import json
from pathlib import Path

from openapideck.config import load_deck_config
from openapideck.contract_diff import diff_specs
from openapideck.demo_specs import get_demo_spec_v1, get_demo_spec_v2
from openapideck.exporters import (
    format_json_report,
    format_markdown_report,
    format_terminal_report,
    render_badge_svg,
    render_deck_svg,
)
from openapideck.mcp_server import OpenAPIDeckMCPServer
from openapideck.mock_engine import MockDeckEngine


def test_load_deck_config_from_dedicated_toml(tmp_path: Path) -> None:
    cfg_path = tmp_path / ".openapideck.toml"
    cfg_path.write_text(
        """
fail_on = "critical"
allow_methods = ["get", "post"]
chaos_rate = 0.25
latency_ms = 15
ignore_rules = ["oas008"]
""",
        encoding="utf-8",
    )
    cfg = load_deck_config(tmp_path)
    assert cfg.fail_on == "critical"
    assert cfg.allow_methods == ["GET", "POST"]
    assert cfg.chaos_rate == 0.25
    assert cfg.latency_ms == 15
    assert cfg.ignore_rules == {"OAS008"}


def test_load_deck_config_from_pyproject_toml(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(
        """
[tool.openapideck]
fail_on = "medium"
chaos_rate = 0.05
""",
        encoding="utf-8",
    )
    cfg = load_deck_config(tmp_path)
    assert cfg.fail_on == "medium"
    assert cfg.chaos_rate == 0.05


def test_collection_envelope_and_put_405_404_routes() -> None:
    envelope_spec = {
        "openapi": "3.1.0",
        "info": {"title": "Envelope API", "version": "1.0.0"},
        "paths": {
            "/tasks": {
                "get": {
                    "operationId": "listTasks",
                    "responses": {
                        "200": {
                            "description": "Wrapped task list",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["items", "total_count"],
                                        "properties": {
                                            "items": {
                                                "type": "array",
                                                "items": {
                                                    "type": "object",
                                                    "required": ["id", "title"],
                                                    "properties": {
                                                        "id": {"type": "integer"},
                                                        "title": {"type": "string", "maxLength": 64},
                                                    },
                                                },
                                            },
                                            "total_count": {"type": "integer"},
                                        },
                                    }
                                }
                            },
                        }
                    },
                },
                "post": {
                    "operationId": "createTask",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "required": ["title"],
                                    "properties": {"title": {"type": "string", "maxLength": 64}},
                                }
                            }
                        },
                    },
                    "responses": {
                        "201": {
                            "description": "Created",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["id", "title"],
                                        "properties": {
                                            "id": {"type": "integer"},
                                            "title": {"type": "string", "maxLength": 64},
                                        },
                                    }
                                }
                            },
                        }
                    },
                },
            },
            "/tasks/{id}": {
                "parameters": [
                    {
                        "name": "id",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "integer"},
                    }
                ],
                "put": {
                    "operationId": "replaceTask",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "required": ["title"],
                                    "properties": {"title": {"type": "string", "maxLength": 64}},
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "Replaced",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["id", "title"],
                                        "properties": {
                                            "id": {"type": "integer"},
                                            "title": {"type": "string", "maxLength": 64},
                                        },
                                    }
                                }
                            },
                        }
                    },
                },
            },
        },
    }
    engine = MockDeckEngine(envelope_spec)
    res_list = engine.handle_request("GET", "/tasks")
    assert res_list.status == 200
    assert res_list.body["total_count"] == 2
    assert len(res_list.body["items"]) == 2

    replaced = engine.handle_request("PUT", "/tasks/1", body={"title": "Updated task"})
    assert replaced.status == 200
    assert replaced.body["id"] == 1
    assert replaced.body["title"] == "Updated task"

    not_allowed = engine.handle_request("DELETE", "/tasks")
    assert not_allowed.status == 405
    assert "GET" in not_allowed.headers["Allow"]

    unknown = engine.handle_request("GET", "/does-not-exist")
    assert unknown.status == 404


def test_exporters_terminal_markdown_json_and_badge_svg() -> None:
    v1 = get_demo_spec_v1()
    v2 = get_demo_spec_v2()
    report = diff_specs(v1, v2)

    term = format_terminal_report(report, is_diff=True)
    assert "Recommended SemVer Bump: MAJOR" in term
    assert "OAS001" in term

    md = format_markdown_report(report, is_diff=True)
    assert "| `OAS001` |" in md

    js = json.loads(format_json_report(report))
    assert js["recommended_bump"] == "MAJOR"

    svg = render_deck_svg(v2, report)
    assert 'width="880"' in svg
    badge = render_badge_svg()
    assert "openapideck" in badge


def test_mcp_inspect_and_list_operation_filters() -> None:
    mcp = OpenAPIDeckMCPServer(get_demo_spec_v1())
    list_res = mcp.call_tool("oas_list_operations", {"tag": "Clusters", "method": "GET"})
    assert list_res["isError"] is False
    listed = json.loads(list_res["content"][0]["text"])
    assert listed["count"] == 2

    insp_res = mcp.call_tool("oas_inspect_operation", {"operation_id": "createCluster"})
    assert insp_res["isError"] is False
    inspected = json.loads(insp_res["content"][0]["text"])
    assert inspected["method"] == "POST"
    assert inspected["mcp_allowed"] is False
    assert "region" in inspected["sampleRequestBody"]
