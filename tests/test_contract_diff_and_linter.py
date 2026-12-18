"""Tests for OAS001-OAS008 breaking-change contract diff engine and spec hygiene linter."""

from __future__ import annotations

import copy

from openapideck.contract_diff import diff_specs
from openapideck.demo_specs import get_demo_spec_v1, get_demo_spec_v2
from openapideck.models import Severity
from openapideck.spec_linter import lint_spec


def test_demo_v1_lints_100_a_plus() -> None:
    report = lint_spec(get_demo_spec_v1())
    assert report.findings == []
    assert report.score == 100
    assert report.grade == "A+"
    assert not report.should_fail(Severity.LOW)


def test_demo_v1_to_v2_detects_all_eight_rules() -> None:
    report = diff_specs(get_demo_spec_v1(), get_demo_spec_v2())
    detected_rules = {f.rule_id for f in report.findings}
    assert detected_rules == {
        "OAS001",
        "OAS002",
        "OAS003",
        "OAS004",
        "OAS005",
        "OAS006",
        "OAS007",
        "OAS008",
    }
    assert report.breaking_count >= 5
    assert report.hygiene_count >= 3
    assert report.recommended_bump == "MAJOR"
    assert report.should_fail(Severity.CRITICAL)


def test_nullable_response_widening_and_request_type_widening() -> None:
    base = {
        "openapi": "3.1.0",
        "info": {"title": "Compat Test", "version": "1.0.0"},
        "paths": {
            "/orders": {
                "post": {
                    "operationId": "createOrder",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "required": ["quantity"],
                                    "properties": {
                                        "quantity": {"type": "integer", "minimum": 1},
                                    },
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "Created",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["order_code"],
                                        "properties": {
                                            "order_code": {"type": "string"},
                                        },
                                    }
                                }
                            },
                        },
                        "400": {
                            "description": "Err",
                            "content": {
                                "application/json": {
                                    "schema": {"type": "object", "properties": {"msg": {"type": "string"}}}
                                }
                            },
                        },
                    },
                }
            }
        },
    }
    candidate = copy.deepcopy(base)
    # Request widening integer -> number is backwards-compatible (non-breaking)
    candidate["paths"]["/orders"]["post"]["requestBody"]["content"]["application/json"]["schema"][
        "properties"
    ]["quantity"]["type"] = "number"
    # Response widening string -> ["string", "null"] IS breaking (OAS003)
    candidate["paths"]["/orders"]["post"]["responses"]["200"]["content"]["application/json"][
        "schema"
    ]["properties"]["order_code"]["type"] = ["string", "null"]

    report = diff_specs(base, candidate, include_hygiene=False)
    assert len(report.findings) == 1
    assert report.findings[0].rule_id == "OAS003"
    assert "nullable" in report.findings[0].message


def test_duplicate_operation_id_and_tightened_oauth_scopes() -> None:
    v1 = get_demo_spec_v1()
    v2 = copy.deepcopy(v1)
    # Tighten scope on GET /clusters from fleet:read -> fleet:read + quotas:admin
    v2["paths"]["/clusters"]["get"]["security"] = [
        {"OAuth2Fleet": ["fleet:read", "quotas:admin"]}
    ]
    # Duplicate operationId
    v2["paths"]["/deployments"]["get"]["operationId"] = "listClusters"

    report = diff_specs(v1, v2)
    rules = {f.rule_id for f in report.findings}
    assert "OAS005" in rules
    assert "OAS006" in rules
