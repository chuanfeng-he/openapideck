"""Built-in Acme Cloud Fleet OpenAPI 3.1 demo specifications (v1.0 clean & v2.0 breaking evolution)."""

from __future__ import annotations

import copy
from typing import Any

_DEMO_SPEC_V1: dict[str, Any] = {
    "openapi": "3.1.0",
    "info": {
        "title": "Acme Cloud Fleet API",
        "version": "1.0.0",
        "description": "Control-plane REST contract for compute clusters, inference deployments, and quota governance.",
    },
    "servers": [
        {"url": "https://api.example.com/v1", "description": "Production control plane"},
    ],
    "components": {
        "securitySchemes": {
            "BearerAuth": {
                "type": "http",
                "scheme": "bearer",
                "bearerFormat": "JWT",
            },
            "OAuth2Fleet": {
                "type": "oauth2",
                "flows": {
                    "clientCredentials": {
                        "tokenUrl": "https://auth.example.com/oauth/token",
                        "scopes": {
                            "fleet:read": "Read clusters and deployments",
                            "fleet:write": "Mutate clusters and deployments",
                            "quotas:admin": "Read privileged quota budgets",
                        },
                    }
                },
            },
        },
        "parameters": {
            "ClusterIdParam": {
                "name": "cluster_id",
                "in": "path",
                "required": True,
                "description": "Unique cluster UUID identifier.",
                "schema": {"type": "string", "format": "uuid", "maxLength": 64},
            },
            "LimitParam": {
                "name": "limit",
                "in": "query",
                "required": False,
                "description": "Maximum items to return per page.",
                "schema": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            },
        },
        "responses": {
            "BadRequest": {
                "description": "Invalid query or malformed request envelope.",
                "content": {
                    "application/json": {
                        "schema": {"$ref": "#/components/schemas/ErrorEnvelope"}
                    }
                },
            },
            "NotFound": {
                "description": "Requested resource does not exist.",
                "content": {
                    "application/json": {
                        "schema": {"$ref": "#/components/schemas/ErrorEnvelope"}
                    }
                },
            },
            "ValidationError": {
                "description": "Schema contract validation failure.",
                "content": {
                    "application/json": {
                        "schema": {"$ref": "#/components/schemas/ErrorEnvelope"}
                    }
                },
            },
        },
        "schemas": {
            "ErrorEnvelope": {
                "type": "object",
                "required": ["error", "status", "message"],
                "properties": {
                    "error": {"type": "string", "maxLength": 64},
                    "status": {"type": "integer", "minimum": 400, "maximum": 599},
                    "message": {"type": "string", "maxLength": 512},
                },
            },
            "Cluster": {
                "type": "object",
                "required": [
                    "cluster_id",
                    "name",
                    "region",
                    "node_count",
                    "status",
                    "owner_email",
                    "created_at",
                ],
                "properties": {
                    "cluster_id": {"type": "string", "format": "uuid"},
                    "name": {"type": "string", "minLength": 2, "maxLength": 64},
                    "region": {
                        "type": "string",
                        "enum": ["us-east", "eu-west", "ap-south"],
                    },
                    "node_count": {"type": "integer", "minimum": 1, "maximum": 256},
                    "tier": {
                        "type": "string",
                        "enum": ["standard", "performance", "gpu-ultra"],
                    },
                    "status": {
                        "type": "string",
                        "enum": ["provisioning", "ready", "scaling", "degraded"],
                    },
                    "owner_email": {"type": "string", "format": "email", "maxLength": 128},
                    "tags": {
                        "type": "array",
                        "maxItems": 16,
                        "items": {"type": "string", "maxLength": 32},
                    },
                    "created_at": {"type": "string", "format": "date-time"},
                },
            },
            "ClusterCreate": {
                "type": "object",
                "required": ["name", "region", "node_count", "owner_email"],
                "additionalProperties": False,
                "properties": {
                    "name": {"type": "string", "minLength": 2, "maxLength": 64},
                    "region": {
                        "type": "string",
                        "enum": ["us-east", "eu-west", "ap-south"],
                    },
                    "node_count": {"type": "integer", "minimum": 1, "maximum": 256},
                    "tier": {
                        "type": "string",
                        "enum": ["standard", "performance", "gpu-ultra"],
                    },
                    "owner_email": {"type": "string", "format": "email", "maxLength": 128},
                    "tags": {
                        "type": "array",
                        "maxItems": 16,
                        "items": {"type": "string", "maxLength": 32},
                    },
                },
            },
            "ClusterUpdate": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "node_count": {"type": "integer", "minimum": 1, "maximum": 256},
                    "tier": {
                        "type": "string",
                        "enum": ["standard", "performance", "gpu-ultra"],
                    },
                    "status": {
                        "type": "string",
                        "enum": ["provisioning", "ready", "scaling", "degraded"],
                    },
                },
            },
            "Deployment": {
                "type": "object",
                "required": [
                    "deployment_id",
                    "cluster_id",
                    "name",
                    "replicas",
                    "total_cents",
                    "status",
                    "created_at",
                ],
                "properties": {
                    "deployment_id": {"type": "string", "format": "uuid"},
                    "cluster_id": {"type": "string", "format": "uuid"},
                    "name": {"type": "string", "minLength": 2, "maxLength": 64},
                    "replicas": {"type": "integer", "minimum": 1, "maximum": 64},
                    "total_cents": {"type": "integer", "minimum": 0, "maximum": 10000000},
                    "status": {"type": "string", "enum": ["active", "rolling", "paused"]},
                    "created_at": {"type": "string", "format": "date-time"},
                },
            },
            "DeploymentCreate": {
                "type": "object",
                "required": ["cluster_id", "name", "replicas", "total_cents"],
                "additionalProperties": False,
                "properties": {
                    "cluster_id": {"type": "string", "format": "uuid", "maxLength": 64},
                    "name": {"type": "string", "minLength": 2, "maxLength": 64},
                    "replicas": {"type": "integer", "minimum": 1, "maximum": 64},
                    "total_cents": {"type": "integer", "minimum": 0, "maximum": 10000000},
                },
            },
            "QuotaSummary": {
                "type": "object",
                "required": [
                    "tenant_name",
                    "max_clusters",
                    "active_clusters",
                    "monthly_budget_cents",
                    "dashboard_url",
                ],
                "properties": {
                    "tenant_name": {"type": "string", "maxLength": 64},
                    "max_clusters": {"type": "integer", "minimum": 1, "maximum": 500},
                    "active_clusters": {"type": "integer", "minimum": 0, "maximum": 500},
                    "monthly_budget_cents": {"type": "integer", "minimum": 0},
                    "dashboard_url": {"type": "string", "format": "uri"},
                },
            },
        },
    },
    "security": [{"OAuth2Fleet": ["fleet:read"]}],
    "paths": {
        "/clusters": {
            "get": {
                "operationId": "listClusters",
                "summary": "List active compute clusters",
                "tags": ["Clusters"],
                "parameters": [
                    {
                        "name": "region",
                        "in": "query",
                        "required": False,
                        "schema": {
                            "type": "string",
                            "enum": ["us-east", "eu-west", "ap-south"],
                        },
                    },
                    {"$ref": "#/components/parameters/LimitParam"},
                ],
                "responses": {
                    "200": {
                        "description": "Cluster collection",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "array",
                                    "items": {"$ref": "#/components/schemas/Cluster"},
                                }
                            }
                        },
                    },
                    "400": {"$ref": "#/components/responses/BadRequest"},
                },
            },
            "post": {
                "operationId": "createCluster",
                "summary": "Provision a new compute cluster",
                "tags": ["Clusters"],
                "security": [{"OAuth2Fleet": ["fleet:write"]}],
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/ClusterCreate"}
                        }
                    },
                },
                "responses": {
                    "201": {
                        "description": "Provisioned cluster",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/Cluster"}
                            }
                        },
                    },
                    "422": {"$ref": "#/components/responses/ValidationError"},
                },
            },
        },
        "/clusters/{cluster_id}": {
            "parameters": [{"$ref": "#/components/parameters/ClusterIdParam"}],
            "get": {
                "operationId": "getCluster",
                "summary": "Inspect a single compute cluster by UUID",
                "tags": ["Clusters"],
                "responses": {
                    "200": {
                        "description": "Cluster details",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/Cluster"}
                            }
                        },
                    },
                    "404": {"$ref": "#/components/responses/NotFound"},
                },
            },
            "patch": {
                "operationId": "updateCluster",
                "summary": "Scale or update cluster attributes",
                "tags": ["Clusters"],
                "security": [{"OAuth2Fleet": ["fleet:write"]}],
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/ClusterUpdate"}
                        }
                    },
                },
                "responses": {
                    "200": {
                        "description": "Updated cluster",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/Cluster"}
                            }
                        },
                    },
                    "404": {"$ref": "#/components/responses/NotFound"},
                    "422": {"$ref": "#/components/responses/ValidationError"},
                },
            },
            "delete": {
                "operationId": "deleteCluster",
                "summary": "Decommission a compute cluster",
                "tags": ["Clusters"],
                "security": [{"OAuth2Fleet": ["fleet:write"]}],
                "responses": {
                    "204": {"description": "Cluster deleted"},
                    "404": {"$ref": "#/components/responses/NotFound"},
                },
            },
        },
        "/deployments": {
            "get": {
                "operationId": "listDeployments",
                "summary": "List inference deployments across clusters",
                "tags": ["Deployments"],
                "parameters": [{"$ref": "#/components/parameters/LimitParam"}],
                "responses": {
                    "200": {
                        "description": "Deployment list",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "array",
                                    "items": {"$ref": "#/components/schemas/Deployment"},
                                }
                            }
                        },
                    },
                    "400": {"$ref": "#/components/responses/BadRequest"},
                },
            },
            "post": {
                "operationId": "createDeployment",
                "summary": "Roll out a new inference deployment",
                "tags": ["Deployments"],
                "security": [{"OAuth2Fleet": ["fleet:write"]}],
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/DeploymentCreate"}
                        }
                    },
                },
                "responses": {
                    "201": {
                        "description": "Created deployment",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/Deployment"}
                            }
                        },
                    },
                    "422": {"$ref": "#/components/responses/ValidationError"},
                },
            },
        },
        "/quotas": {
            "get": {
                "operationId": "getQuotas",
                "summary": "Read tenant quota utilization and dashboard summary",
                "tags": ["Governance"],
                "security": [],
                "responses": {
                    "200": {
                        "description": "Current quota summary",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/QuotaSummary"}
                            }
                        },
                    },
                    "400": {"$ref": "#/components/responses/BadRequest"},
                },
            }
        },
        "/legacy/metrics": {
            "get": {
                "operationId": "getLegacyMetrics",
                "summary": "Read v1 legacy fleet telemetry counters",
                "tags": ["Governance"],
                "responses": {
                    "200": {
                        "description": "Telemetry counters",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "required": ["uptime_seconds", "status"],
                                    "properties": {
                                        "uptime_seconds": {"type": "integer", "minimum": 0},
                                        "status": {"type": "string", "enum": ["healthy"]},
                                    },
                                }
                            }
                        },
                    },
                    "400": {"$ref": "#/components/responses/BadRequest"},
                },
            }
        },
    },
}


def get_demo_spec_v1() -> dict[str, Any]:
    """Return a fresh copy of Acme Cloud Fleet API v1.0.0 (100/100 A+ clean contract)."""
    return copy.deepcopy(_DEMO_SPEC_V1)


def get_demo_spec_v2() -> dict[str, Any]:
    """Return Acme Cloud Fleet API v2.0.0 containing intentional OAS001-OAS008 regressions."""
    v2 = copy.deepcopy(_DEMO_SPEC_V1)
    v2["info"]["version"] = "2.0.0"

    # OAS001 (CRITICAL): Remove /legacy/metrics endpoint
    del v2["paths"]["/legacy/metrics"]

    # OAS002 (CRITICAL): Add newly required property `cost_center_code` to ClusterCreate
    cluster_create = v2["components"]["schemas"]["ClusterCreate"]
    cluster_create["required"].append("cost_center_code")
    cluster_create["properties"]["cost_center_code"] = {
        "type": "string",
        "minLength": 3,
        "maxLength": 16,
    }

    # OAS003 (HIGH): Incompatible property type change (`integer` -> `string`) on Cluster.node_count
    # and narrowed enum on GET /clusters `region` query parameter
    v2["components"]["schemas"]["Cluster"]["properties"]["node_count"] = {
        "type": "string",
        "maxLength": 16,
    }
    v2["paths"]["/clusters"]["get"]["parameters"][0]["schema"]["enum"] = [
        "us-east",
        "eu-west",
    ]

    # OAS004 (HIGH): Remove documented 200 response field `monthly_budget_cents` from QuotaSummary
    quota_schema = v2["components"]["schemas"]["QuotaSummary"]
    quota_schema["required"].remove("monthly_budget_cents")
    del quota_schema["properties"]["monthly_budget_cents"]

    # OAS005 (MEDIUM): Add mandatory auth scheme & privileged scope to previously public GET /quotas
    v2["paths"]["/quotas"]["get"]["security"] = [{"OAuth2Fleet": ["quotas:admin"]}]

    # OAS006, OAS007, OAS008: Add new endpoint missing operationId, unconstrained inputs, no error schema
    v2["paths"]["/audits/export"] = {
        "post": {
            "summary": "Trigger asynchronous audit log export",
            "tags": ["Governance"],
            "requestBody": {
                "required": True,
                "content": {
                    "application/json": {
                        "schema": {
                            "type": "object",
                            "required": ["filter_query", "resource_ids"],
                            "properties": {
                                "filter_query": {"type": "string"},
                                "resource_ids": {
                                    "type": "array",
                                    "items": {"type": "string", "maxLength": 64},
                                },
                            },
                        }
                    }
                },
            },
            "responses": {
                "202": {
                    "description": "Export job accepted",
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "required": ["job_id"],
                                "properties": {
                                    "job_id": {"type": "string", "format": "uuid"},
                                },
                            }
                        }
                    },
                }
            },
        }
    }
    return v2
