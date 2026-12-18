"""Tests for Stateful CRUD Mock Server, 422 Schema Validation, Chaos Flags, and Dark-Mode Studio."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from openapideck.demo_specs import get_demo_spec_v1
from openapideck.mock_engine import (
    MockDeckEngine,
    running_mock_server,
    synthesize_from_schema,
)
from openapideck.studio_server import render_studio_html, running_studio_server


def test_deterministic_schema_synthesis() -> None:
    schema = {
        "type": "object",
        "properties": {
            "user_id": {"type": "string", "format": "uuid"},
            "contact_email": {"type": "string", "format": "email"},
            "created_at": {"type": "string", "format": "date-time"},
            "portal_url": {"type": "string", "format": "uri"},
            "total_cents": {"type": "integer", "minimum": 500, "maximum": 50000},
            "status": {"type": "string", "enum": ["active", "pending"]},
        },
    }
    first = synthesize_from_schema(schema, seed=1)
    second = synthesize_from_schema(schema, seed=1)
    assert first == second
    assert first["contact_email"].endswith("@example.com")
    assert first["portal_url"].startswith("https://api.example.com/")
    assert first["status"] in ("active", "pending")
    assert 500 <= first["total_cents"] <= 50000


def test_stateful_crud_lifecycle_in_memory() -> None:
    engine = MockDeckEngine(get_demo_spec_v1())

    # Initial seeded clusters
    initial = engine.handle_request("GET", "/clusters")
    assert initial.status == 200
    assert len(initial.body) == 2

    # Create a new cluster
    create_payload = {
        "name": "ap-gpu-cluster",
        "region": "ap-south",
        "node_count": 32,
        "tier": "gpu-ultra",
        "owner_email": "platform@example.com",
        "tags": ["gpu", "prod"],
    }
    created = engine.handle_request("POST", "/clusters", body=create_payload)
    assert created.status == 201
    cid = created.body["cluster_id"]
    assert created.body["name"] == "ap-gpu-cluster"

    # Verify filtered GET returns the newly created cluster
    filtered = engine.handle_request("GET", "/clusters?region=ap-south")
    assert filtered.status == 200
    assert any(item["cluster_id"] == cid for item in filtered.body)

    # Fetch single cluster by ID
    fetched = engine.handle_request("GET", f"/clusters/{cid}")
    assert fetched.status == 200
    assert fetched.body["node_count"] == 32

    # Patch cluster node_count and status
    patched = engine.handle_request(
        "PATCH",
        f"/clusters/{cid}",
        body={"node_count": 64, "status": "scaling"},
    )
    assert patched.status == 200
    assert patched.body["node_count"] == 64
    assert patched.body["status"] == "scaling"

    # Delete cluster
    deleted = engine.handle_request("DELETE", f"/clusters/{cid}")
    assert deleted.status == 204
    assert deleted.body is None

    # Subsequent GET returns 404 NotFound
    after_del = engine.handle_request("GET", f"/clusters/{cid}")
    assert after_del.status == 404


def test_422_contract_validation_diagnostics() -> None:
    engine = MockDeckEngine(get_demo_spec_v1())

    # Invalid enum, boolean passed for integer, invalid email, unexpected extra field
    bad_req = engine.handle_request(
        "POST",
        "/clusters",
        body={
            "name": "x",  # minLength is 2
            "region": "moon-base",
            "node_count": True,  # bool must not pass integer check
            "owner_email": "not-an-email",
            "undeclared_field": 123,
        },
    )
    assert bad_req.status == 422
    assert bad_req.body["error"] == "ContractValidationError"
    rules = {issue["rule"] for issue in bad_req.body["issues"]}
    assert {"minLength", "enum", "type", "format", "additionalProperties"}.issubset(rules)

    # Query param exceeding maximum=100
    bad_query = engine.handle_request("GET", "/clusters?limit=999")
    assert bad_query.status == 422
    assert bad_query.body["issues"][0]["rule"] == "maximum"

    # Malformed raw JSON
    bad_json = engine.handle_request("POST", "/clusters", raw_body="{broken_json")
    assert bad_json.status == 422
    assert bad_json.body["issues"][0]["rule"] == "json"


def test_chaos_fault_injection() -> None:
    chaos_engine = MockDeckEngine(get_demo_spec_v1(), chaos_rate=1.0)
    resp = chaos_engine.handle_request("GET", "/quotas")
    assert resp.status == 503
    assert resp.chaos_injected is True
    assert resp.headers.get("X-OpenAPIDeck-Chaos") == "injected"


def test_live_ephemeral_mock_http_server() -> None:
    engine = MockDeckEngine(get_demo_spec_v1())
    with running_mock_server(engine) as (_, base_url):
        # POST over real HTTP loopback socket
        payload = json.dumps(
            {
                "name": "live-http-cluster",
                "region": "eu-west",
                "node_count": 4,
                "owner_email": "http-test@example.com",
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{base_url}/clusters",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            assert resp.status == 201
            created = json.loads(resp.read().decode("utf-8"))
            assert created["name"] == "live-http-cluster"

        # 422 validation error over real HTTP
        bad_req = urllib.request.Request(
            f"{base_url}/clusters?limit=500",
            method="GET",
        )
        try:
            urllib.request.urlopen(bad_req, timeout=5.0)
            raise AssertionError("Expected HTTPError 422")
        except urllib.error.HTTPError as exc:
            assert exc.code == 422
            err_body = json.loads(exc.read().decode("utf-8"))
            assert err_body["error"] == "ContractValidationError"


def test_studio_live_server_and_standalone_export() -> None:
    spec = get_demo_spec_v1()
    spec["info"]["description"] = "Safe XSS check </script><script>alert(1)</script>"
    engine = MockDeckEngine(spec)

    exported_html = render_studio_html(engine, standalone=True)
    assert "STANDALONE STATIC DECK" in exported_html
    assert "</script><script>alert(1)" not in exported_html
    assert "Send Live Mock Request" in exported_html

    with running_studio_server(engine) as (_, base_url):
        with urllib.request.urlopen(f"{base_url}/", timeout=5.0) as ui_resp:
            assert ui_resp.status == 200
            html_body = ui_resp.read().decode("utf-8")
            assert "LIVE STATEFUL MOCK SERVER" in html_body

        proxy_payload = json.dumps(
            {"method": "GET", "url": "/quotas", "raw_body": None}
        ).encode("utf-8")
        proxy_req = urllib.request.Request(
            f"{base_url}/__deck/request",
            data=proxy_payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(proxy_req, timeout=5.0) as p_resp:
            envelope = json.loads(p_resp.read().decode("utf-8"))
            assert envelope["status"] == 200
            assert "monthly_budget_cents" in envelope["body"]

        with urllib.request.urlopen(f"{base_url}/__deck/logs", timeout=5.0) as log_resp:
            logs_data = json.loads(log_resp.read().decode("utf-8"))
            assert len(logs_data["logs"]) >= 1
