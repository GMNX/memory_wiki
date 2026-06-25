from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import date
from typing import Any

from pydantic import Field, model_validator

from app.clients.storage import MemoryStorage
from app.core.errors import InvalidExtractionError, NotFoundError
from app.domain.memory import (
    DecisionKind,
    EntityKind,
    MemoryDocument,
    TaskState,
    build_task_path,
    normalize_name,
    parse_decision_identity,
    parse_document,
)
from app.services.schemas import StrictBaseModel
from app.services.schema_utils import make_openai_strict_schema

logger = logging.getLogger(__name__)


class LookupCanonicalEntitiesArgs(StrictBaseModel):
    names: list[str] = Field(min_length=1, max_length=25)


class GetEntityMemorySummaryArgs(StrictBaseModel):
    path: str | None = None
    canonical_name: str | None = None
    kind: EntityKind | None = None

    @model_validator(mode="after")
    def validate_locator(self) -> "GetEntityMemorySummaryArgs":
        if self.path:
            return self
        if self.canonical_name and self.kind:
            return self
        raise ValueError("Provide either path or canonical_name + kind")


class ListRelatedEntitiesArgs(StrictBaseModel):
    mention: str


class GetExistingTaskStateArgs(StrictBaseModel):
    title: str


class GetDecisionHistoryArgs(StrictBaseModel):
    decision_kind: DecisionKind | None = None
    subject_kind: EntityKind
    subject_canonical_name: str
    date_from: date | None = None
    date_to: date | None = None


@dataclass(slots=True)
class EntityRecord:
    kind: EntityKind
    path: str
    document: MemoryDocument


class ExtractionToolService:
    def __init__(self, storage: MemoryStorage):
        self.storage = storage

    def tool_definitions(self) -> list[dict[str, Any]]:
        return [
            self._build_tool_definition(
                name="lookup_canonical_entities",
                description="Look up exact canonical entity matches by canonical name or alias using current backend state.",
                schema=make_openai_strict_schema(LookupCanonicalEntitiesArgs.model_json_schema()),
            ),
            self._build_tool_definition(
                name="get_entity_memory_summary",
                description="Read the deterministic summary and recent facts for an existing entity document.",
                schema=make_openai_strict_schema(GetEntityMemorySummaryArgs.model_json_schema()),
            ),
            self._build_tool_definition(
                name="list_related_entities",
                description="List entities related by shared source transcript IDs to an exact entity match.",
                schema=make_openai_strict_schema(ListRelatedEntitiesArgs.model_json_schema()),
            ),
            self._build_tool_definition(
                name="get_existing_task_state",
                description="Check whether a task already exists and return its current deterministic open or closed state.",
                schema=make_openai_strict_schema(GetExistingTaskStateArgs.model_json_schema()),
            ),
            self._build_tool_definition(
                name="get_decision_history",
                description="Return prior decisions for an exact subject identity within an optional date window.",
                schema=make_openai_strict_schema(GetDecisionHistoryArgs.model_json_schema()),
            ),
        ]

    def execute(self, *, name: str, arguments_json: str, namespace: str | None) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            parsed_args = self._parse_arguments(name, arguments_json)
            if name == "lookup_canonical_entities":
                result = self.lookup_canonical_entities(parsed_args, namespace=namespace)
            elif name == "get_entity_memory_summary":
                result = self.get_entity_memory_summary(parsed_args, namespace=namespace)
            elif name == "list_related_entities":
                result = self.list_related_entities(parsed_args, namespace=namespace)
            elif name == "get_existing_task_state":
                result = self.get_existing_task_state(parsed_args, namespace=namespace)
            elif name == "get_decision_history":
                result = self.get_decision_history(parsed_args, namespace=namespace)
            else:
                raise InvalidExtractionError(
                    f"Model requested unknown extraction tool '{name}'",
                    {"tool_name": name},
                )
        except json.JSONDecodeError as exc:
            raise InvalidExtractionError(
                f"Model supplied malformed JSON arguments for tool '{name}'",
                {"tool_name": name, "arguments": arguments_json},
            ) from exc
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        result_count = len(result.get("results", [])) if isinstance(result.get("results"), list) else result.get("count")
        logger.info(
            "Extraction tool executed",
            extra={"tool_name": name, "duration_ms": duration_ms, "result_count": result_count},
        )
        return result

    def lookup_canonical_entities(self, args: LookupCanonicalEntitiesArgs, *, namespace: str | None) -> dict[str, Any]:
        records = self._load_entity_records(namespace=namespace)
        results: list[dict[str, Any]] = []
        for raw_name in args.names:
            normalized_query = normalize_name(raw_name)
            matches = [
                self._serialize_entity_record(record)
                for record in records
                if self._record_matches_name(record, normalized_query)
            ]
            results.append({"query": normalized_query, "matches": matches})
        return {"results": results}

    def get_entity_memory_summary(self, args: GetEntityMemorySummaryArgs, *, namespace: str | None) -> dict[str, Any]:
        path = args.path or self._resolve_entity_path(normalize_name(args.canonical_name or ""), args.kind, namespace=namespace)
        if not path:
            return {"found": False}
        document = self._read_document(path, namespace=namespace)
        return {
            "found": True,
            "entity": {
                "path": path,
                "kind": document.content_type.value,
                "canonical_name": document.canonical_name,
                "title": document.title,
                "aliases": document.aliases,
                "current_summary": document.current_summary[:8],
                "recent_facts": [
                    {
                        "timestamp": fact.timestamp,
                        "transcript_id": fact.transcript_id,
                        "text": fact.text,
                    }
                    for fact in document.chronological_facts[-8:]
                ],
                "source_transcript_ids": document.source_transcript_ids,
            },
        }

    def list_related_entities(self, args: ListRelatedEntitiesArgs, *, namespace: str | None) -> dict[str, Any]:
        records = self._load_entity_records(namespace=namespace)
        normalized_query = normalize_name(args.mention)
        anchor_records = [record for record in records if self._record_matches_name(record, normalized_query)]
        related: list[dict[str, Any]] = []
        seen_paths: set[str] = set()
        anchor_source_ids = {
            source_id
            for record in anchor_records
            for source_id in record.document.source_transcript_ids
        }
        for record in records:
            if record.path in {anchor.path for anchor in anchor_records}:
                continue
            if anchor_source_ids.intersection(record.document.source_transcript_ids):
                seen_paths.add(record.path)
                related.append(self._serialize_entity_record(record))
        return {
            "query": normalized_query,
            "anchors": [self._serialize_entity_record(record) for record in anchor_records],
            "entities": sorted(related, key=lambda item: item["path"]),
        }

    def get_existing_task_state(self, args: GetExistingTaskStateArgs, *, namespace: str | None) -> dict[str, Any]:
        normalized_title = normalize_name(args.title)
        states: list[dict[str, Any]] = []
        for status in (TaskState.open, TaskState.closed):
            path, _ = build_task_path(normalized_title, status)
            if not self.storage.path_exists(path, namespace=namespace):
                continue
            document = self._read_document(path, namespace=namespace)
            states.append(
                {
                    "status": status.value,
                    "path": path,
                    "title": document.title,
                    "canonical_name": document.canonical_name,
                    "current_summary": document.current_summary[:6],
                    "source_transcript_ids": document.source_transcript_ids,
                }
            )
        return {
            "title": normalized_title,
            "exists": bool(states),
            "states": states,
            "canonical_state": states[0]["status"] if len(states) == 1 else None,
        }

    def get_decision_history(self, args: GetDecisionHistoryArgs, *, namespace: str | None) -> dict[str, Any]:
        subject_name = normalize_name(args.subject_canonical_name)
        decisions: list[dict[str, Any]] = []
        for key in self.storage.list_all_keys(namespace=namespace, prefix="decisions/"):
            if not key.endswith(".txt"):
                continue
            document = self._read_document(key, namespace=namespace)
            if document.content_type.value != "decision":
                continue
            try:
                decision_kind, decision_subject_kind, decision_subject_name, _ = parse_decision_identity(document.canonical_name)
            except Exception:
                continue
            if decision_subject_kind is not args.subject_kind or decision_subject_name.casefold() != subject_name.casefold():
                continue
            if args.decision_kind and decision_kind is not args.decision_kind:
                continue
            decision_date = self._extract_decision_date(document)
            if args.date_from and decision_date and decision_date < args.date_from:
                continue
            if args.date_to and decision_date and decision_date > args.date_to:
                continue
            decisions.append(
                {
                    "path": key,
                    "canonical_name": document.canonical_name,
                    "title": document.title,
                    "occurred_at": decision_date.isoformat() if decision_date else None,
                    "summary": document.current_summary[:4],
                    "source_transcript_ids": document.source_transcript_ids,
                }
            )
        return {
            "decision_kind": args.decision_kind.value if args.decision_kind else None,
            "subject_kind": args.subject_kind.value,
            "subject_canonical_name": subject_name,
            "count": len(decisions),
            "results": sorted(decisions, key=lambda item: item["occurred_at"] or ""),
        }

    @staticmethod
    def _build_tool_definition(*, name: str, description: str, schema: dict[str, Any]) -> dict[str, Any]:
        return {
            "type": "function",
            "name": name,
            "description": description,
            "parameters": schema,
            "strict": True,
        }

    def _parse_arguments(self, name: str, arguments_json: str) -> StrictBaseModel:
        payload = json.loads(arguments_json)
        try:
            if name == "lookup_canonical_entities":
                return LookupCanonicalEntitiesArgs.model_validate(payload)
            if name == "get_entity_memory_summary":
                return GetEntityMemorySummaryArgs.model_validate(payload)
            if name == "list_related_entities":
                return ListRelatedEntitiesArgs.model_validate(payload)
            if name == "get_existing_task_state":
                return GetExistingTaskStateArgs.model_validate(payload)
            if name == "get_decision_history":
                return GetDecisionHistoryArgs.model_validate(payload)
        except Exception as exc:
            raise InvalidExtractionError(
                f"Model supplied invalid arguments for tool '{name}'",
                {"tool_name": name, "arguments": payload},
            ) from exc
        raise InvalidExtractionError(f"Model requested unknown extraction tool '{name}'", {"tool_name": name})

    def _load_entity_records(self, *, namespace: str | None) -> list[EntityRecord]:
        records: list[EntityRecord] = []
        for key in self.storage.list_all_keys(namespace=namespace, prefix="entities/"):
            if not key.endswith(".txt"):
                continue
            document = self._read_document(key, namespace=namespace)
            records.append(
                EntityRecord(
                    kind=EntityKind(document.content_type.value),
                    path=key,
                    document=document,
                )
            )
        return sorted(records, key=lambda item: item.path)

    def _resolve_entity_path(self, canonical_name: str, kind: EntityKind | None, *, namespace: str | None) -> str | None:
        if kind is None:
            return None
        for record in self._load_entity_records(namespace=namespace):
            if record.kind is kind and normalize_name(record.document.canonical_name).casefold() == canonical_name.casefold():
                return record.path
        return None

    def _read_document(self, path: str, *, namespace: str | None) -> MemoryDocument:
        try:
            content, _ = self.storage.read_text(path, namespace=namespace)
        except NotFoundError:
            raise
        return parse_document(content)

    @staticmethod
    def _record_matches_name(record: EntityRecord, normalized_query: str) -> bool:
        candidates = [record.document.canonical_name, *record.document.aliases]
        for candidate in candidates:
            if normalize_name(candidate).casefold() == normalized_query.casefold():
                return True
        return False

    @staticmethod
    def _serialize_entity_record(record: EntityRecord) -> dict[str, Any]:
        return {
            "kind": record.kind.value,
            "path": record.path,
            "canonical_name": record.document.canonical_name,
            "display_name": record.document.title,
            "aliases": record.document.aliases,
            "current_summary": record.document.current_summary[:5],
            "source_transcript_ids": record.document.source_transcript_ids,
        }

    @staticmethod
    def _extract_decision_date(document: MemoryDocument) -> date | None:
        for fact in document.chronological_facts:
            try:
                return date.fromisoformat(fact.timestamp[:10])
            except ValueError:
                continue
        return None
