import json

import pytest

from app.clients.openai_client import OpenAIClient
from app.core.config import Settings
from app.core.errors import InvalidExtractionError


class StubResponses:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._responses.pop(0)


class StubFunctionCall:
    type = "function_call"

    def __init__(self, *, name, arguments, call_id):
        self.name = name
        self.arguments = arguments
        self.call_id = call_id


class StubResponse:
    def __init__(self, *, response_id, output=None, output_text=None):
        self.id = response_id
        self.output = output or []
        self.output_text = output_text


class StubToolService:
    def __init__(self):
        self.executed = []

    def tool_definitions(self):
        return [{"type": "function", "name": "lookup_canonical_entities", "parameters": {"type": "object"}}]

    def execute(self, *, name, arguments_json, namespace):
        self.executed.append((name, arguments_json, namespace))
        return {"results": [{"query": "Helios Bioworks", "matches": []}]}


def build_settings() -> Settings:
    return Settings(
        DATABASE_URL="sqlite:////tmp/memory-wiki-openai-client.db",
        REDIS_URL="redis://localhost:6379/0",
        MINIO_ENDPOINT="http://minio:9000",
        MINIO_ACCESS_KEY="x",
        MINIO_SECRET_KEY="x",
        MINIO_BUCKET="memory-wiki-test",
        OPENAI_API_KEY="test",
    )


def test_openai_client_executes_tool_calls_before_final_parse():
    tool_service = StubToolService()
    client = OpenAIClient(build_settings(), tool_service=tool_service)
    client.client.responses = StubResponses(
        [
            StubResponse(
                response_id="resp-1",
                output=[StubFunctionCall(name="lookup_canonical_entities", arguments='{"names":["Helios Bioworks"]}', call_id="call-1")],
            ),
            StubResponse(
                response_id="resp-2",
                output_text=json.dumps({"entities": [], "tasks": [], "decisions": []}),
            ),
        ]
    )

    result = client.extract_memory({"conversation": []}, namespace="namespaces/rebuild-1")

    assert tool_service.executed == [("lookup_canonical_entities", '{"names":["Helios Bioworks"]}', "namespaces/rebuild-1")]
    assert client.client.responses.calls[1]["previous_response_id"] == "resp-1"
    assert client.client.responses.calls[1]["input"][0]["type"] == "function_call_output"
    assert result.entities == []
    assert result.tasks == []
    assert result.decisions == []


def test_openai_client_rejects_malformed_tool_call():
    tool_service = StubToolService()
    client = OpenAIClient(build_settings(), tool_service=tool_service)
    client.client.responses = StubResponses([StubResponse(response_id="resp-1", output=[{"type": "function_call", "arguments": "{}"}])])

    with pytest.raises(InvalidExtractionError):
        client.extract_memory({"conversation": []})
