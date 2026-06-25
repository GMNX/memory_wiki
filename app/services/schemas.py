from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.memory import DecisionEntityRole, DecisionKind, EntityKind, TaskState


class StrictBaseModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EvidenceSnippet(StrictBaseModel):
    snippet: str

    @field_validator("snippet")
    @classmethod
    def validate_snippet(cls, value: str) -> str:
        normalized = " ".join(value.strip().split())
        if not normalized:
            raise ValueError("Evidence snippet cannot be empty")
        return normalized


class ExtractedEntity(StrictBaseModel):
    kind: EntityKind
    canonical_name: str
    display_name: str
    aliases: list[str]
    facts: list[str] = Field(min_length=1)
    evidence: list[EvidenceSnippet]
    resolved_against_existing: bool = False
    matched_existing_kind: EntityKind | None = None

    @field_validator("canonical_name", "display_name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        normalized = " ".join(value.strip().split())
        if not normalized:
            raise ValueError("Entity names cannot be empty")
        return normalized


class ExtractedTask(StrictBaseModel):
    title: str
    status: TaskState
    details: list[str] = Field(min_length=1)
    evidence: list[EvidenceSnippet]
    existing_state_seen: TaskState | None = None

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        normalized = " ".join(value.strip().split())
        if not normalized:
            raise ValueError("Task title cannot be empty")
        return normalized


class DecisionEntityRef(StrictBaseModel):
    kind: EntityKind
    canonical_name: str
    role: DecisionEntityRole

    @field_validator("canonical_name")
    @classmethod
    def validate_canonical_name(cls, value: str) -> str:
        normalized = " ".join(value.strip().split())
        if not normalized:
            raise ValueError("Decision related entity canonical name cannot be empty")
        return normalized


class ExtractedDecision(StrictBaseModel):
    decision_kind: DecisionKind
    subject_kind: EntityKind
    subject_canonical_name: str
    related_entities: list[DecisionEntityRef]
    summary: str
    occurred_at: date
    evidence: list[EvidenceSnippet]
    related_existing_decision: str | None = None

    @field_validator("subject_canonical_name", "summary")
    @classmethod
    def validate_decision_fields(cls, value: str) -> str:
        normalized = " ".join(value.strip().split())
        if not normalized:
            raise ValueError("Decision fields cannot be empty")
        return normalized


class ExtractedMemory(StrictBaseModel):
    entities: list[ExtractedEntity]
    tasks: list[ExtractedTask]
    decisions: list[ExtractedDecision]
