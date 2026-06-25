from __future__ import annotations

from copy import deepcopy
from typing import Any


def make_openai_strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
    normalized = deepcopy(schema)
    _normalize_schema_node(normalized)
    return normalized


def _normalize_schema_node(node: Any) -> None:
    if isinstance(node, dict):
        node.pop("default", None)
        if node.get("type") == "object" and "properties" in node:
            properties = node["properties"]
            node["required"] = list(properties.keys())
        for value in node.values():
            _normalize_schema_node(value)
    elif isinstance(node, list):
        for item in node:
            _normalize_schema_node(item)
