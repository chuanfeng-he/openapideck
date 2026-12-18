"""Tests for zero-dependency OpenAPI 3.0 / 3.1 JSON, JSONC, YAML loader and cycle-safe $ref resolver."""

from __future__ import annotations

from pathlib import Path

import pytest

from openapideck.spec_loader import (
    SpecLoadError,
    extract_operations,
    load_spec,
    resolve_spec,
)


def test_load_jsonc_with_comments_and_trailing_commas() -> None:
    raw_jsonc = """
    // Leading single-line comment
    {
      "openapi": "3.1.0",
      "info": {
        "title": "JSONC Service",
        "version": "1.2.0", /* inline block comment */
      },
      "servers": [
        { "url": "https://api.example.com/v1", },
      ],
      "paths": {
        "/ping": {
          "get": {
            "operationId": "pingHealth",
            "responses": {
              "200": {
                "description": "OK // keep double slash inside strings",
              },
            },
          },
        },
      },
    }
    """
    spec = load_spec(raw_jsonc)
    assert spec["info"]["title"] == "JSONC Service"
    assert spec["servers"][0]["url"] == "https://api.example.com/v1"
    ops = extract_operations(spec)
    assert len(ops) == 1
    assert ops[0].operation_id == "pingHealth"


def test_load_yaml_subset_with_refs(tmp_path: Path) -> None:
    yaml_content = """---
openapi: 3.0.3
info:
  title: Fleet YAML Contract
  version: "1.0.0"
  description: |
    Multi-line block description
    for OpenAPI YAML subset parser.
components:
  parameters:
    ItemId:
      name: item_id
      in: path
      required: true
      schema:
        type: string
        maxLength: 36
  schemas:
    Item:
      type: object
      required: [id, label]
      properties:
        id:
          type: string
          format: uuid
        label:
          type: string
          maxLength: 40
paths:
  /items/{item_id}:
    parameters:
      - $ref: "#/components/parameters/ItemId"
    get:
      operationId: getItem
      tags:
        - Items
      responses:
        "200":
          description: Found item
          content:
            application/json:
              schema:
                $ref: "#/components/schemas/Item"
"""
    spec_file = tmp_path / "fleet.yaml"
    spec_file.write_text(yaml_content, encoding="utf-8")

    loaded = load_spec(spec_file)
    ops = extract_operations(loaded)
    assert len(ops) == 1
    op = ops[0]
    assert op.method == "GET"
    assert op.path == "/items/{item_id}"
    assert op.parameters[0]["name"] == "item_id"
    resp_schema = op.responses["200"]["content"]["application/json"]["schema"]
    assert resp_schema["required"] == ["id", "label"]


def test_circular_ref_cycle_protection() -> None:
    recursive_spec = {
        "openapi": "3.1.0",
        "info": {"title": "Recursive Tree API", "version": "1.0.0"},
        "components": {
            "schemas": {
                "TreeNode": {
                    "type": "object",
                    "required": ["id"],
                    "properties": {
                        "id": {"type": "string", "maxLength": 32},
                        "parent": {"$ref": "#/components/schemas/TreeNode"},
                        "children": {
                            "type": "array",
                            "maxItems": 10,
                            "items": {"$ref": "#/components/schemas/TreeNode"},
                        },
                    },
                }
            }
        },
        "paths": {
            "/nodes": {
                "get": {
                    "operationId": "getRootNode",
                    "responses": {
                        "200": {
                            "description": "Root node",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/TreeNode"}
                                }
                            },
                        }
                    },
                }
            }
        },
    }
    resolved = resolve_spec(recursive_spec)
    node_schema = resolved["paths"]["/nodes"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]
    assert node_schema["properties"]["parent"]["$circular_ref"] == "#/components/schemas/TreeNode"
    assert (
        node_schema["properties"]["children"]["items"]["$circular_ref"]
        == "#/components/schemas/TreeNode"
    )


def test_unresolvable_pointer_raises_spec_load_error() -> None:
    broken = {
        "openapi": "3.1.0",
        "info": {"title": "Broken", "version": "1.0.0"},
        "paths": {
            "/broken": {
                "get": {
                    "responses": {
                        "200": {"$ref": "#/components/responses/DoesNotExist"}
                    }
                }
            }
        },
    }
    with pytest.raises(SpecLoadError, match="DoesNotExist"):
        load_spec(broken)
