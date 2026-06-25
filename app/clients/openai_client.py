from __future__ import annotations

import json
from typing import Any

from openai import OpenAI

from app.core.config import Settings
from app.core.errors import InvalidExtractionError
from app.prompts.templates import EXTRACTION_SYSTEM_PROMPT
from app.services.extraction_tools import ExtractionToolService
from app.services.schemas import ExtractedMemory
from app.services.schema_utils import make_openai_strict_schema


class OpenAIClient:
    def __init__(self, settings: Settings, tool_service: ExtractionToolService | None = None):
        self.settings = settings
        self.client = OpenAI(api_key=settings.openai_api_key, timeout=settings.openai_timeout_seconds)
        self.tool_service = tool_service

    def extract_memory(self, payload: dict[str, Any], *, namespace: str | None = None, allow_tools: bool = True) -> ExtractedMemory:
        schema = make_openai_strict_schema(ExtractedMemory.model_json_schema())
        request_kwargs = {
            "model": self.settings.openai_model,
            "instructions": EXTRACTION_SYSTEM_PROMPT,
            "reasoning": {"effort": self.settings.openai_reasoning_effort},
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "memory_extraction",
                    "strict": True,
                    "schema": schema,
                }
            },
        }
        if self.tool_service and allow_tools:
            request_kwargs["tools"] = self.tool_service.tool_definitions()
            request_kwargs["tool_choice"] = "auto"
            request_kwargs["max_tool_calls"] = self.settings.openai_max_tool_calls
            request_kwargs["parallel_tool_calls"] = False

        response = self.client.responses.create(
            input=[{"role": "user", "content": json.dumps(payload)}],
            **request_kwargs,
        )
        tool_round = 0
        while self.tool_service and allow_tools:
            tool_calls = self._extract_tool_calls(response)
            if not tool_calls:
                break
            tool_round += 1
            if tool_round > self.settings.openai_max_tool_rounds:
                raise InvalidExtractionError(
                    "Extraction exceeded the maximum number of tool rounds",
                    {"max_tool_rounds": self.settings.openai_max_tool_rounds},
                )
            tool_outputs = []
            for call in tool_calls:
                result = self.tool_service.execute(
                    name=call["name"],
                    arguments_json=call["arguments"],
                    namespace=namespace,
                )
                tool_outputs.append(
                    {
                        "type": "function_call_output",
                        "call_id": call["call_id"],
                        "output": json.dumps(result),
                    }
                )
            response = self.client.responses.create(
                previous_response_id=response.id,
                input=tool_outputs,
                **request_kwargs,
            )

        parsed = self._extract_text(response)
        return ExtractedMemory.model_validate_json(parsed)

    @staticmethod
    def _extract_tool_calls(response: Any) -> list[dict[str, str]]:
        output = getattr(response, "output", None) or []
        calls: list[dict[str, str]] = []
        for item in output:
            item_type = getattr(item, "type", None) or item.get("type")
            if item_type != "function_call":
                continue
            arguments = getattr(item, "arguments", None) or item.get("arguments")
            name = getattr(item, "name", None) or item.get("name")
            call_id = getattr(item, "call_id", None) or item.get("call_id")
            if not name or not call_id:
                raise InvalidExtractionError("Model returned a malformed tool call", {"tool_call": str(item)})
            calls.append({"name": name, "arguments": arguments or "{}", "call_id": call_id})
        return calls

    @staticmethod
    def _extract_text(response: Any) -> str:
        if hasattr(response, "output_text") and response.output_text:
            return response.output_text

        output = getattr(response, "output", None) or []
        collected: list[str] = []
        for item in output:
            content = getattr(item, "content", None) or item.get("content", [])
            for part in content:
                text = getattr(part, "text", None) or part.get("text")
                if text:
                    collected.append(text)
        if not collected:
            raise ValueError("OpenAI response did not contain text output")
        return "\n".join(collected)
