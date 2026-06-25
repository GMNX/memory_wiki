from app.services.schema_utils import make_openai_strict_schema


def test_make_openai_strict_schema_requires_nullable_fields():
    raw_schema = {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "optional_value": {
                "anyOf": [{"type": "string"}, {"type": "null"}],
                "default": None,
            },
        },
        "required": ["name"],
    }

    strict_schema = make_openai_strict_schema(raw_schema)

    assert strict_schema["required"] == ["name", "optional_value"]
    assert "default" not in strict_schema["properties"]["optional_value"]
