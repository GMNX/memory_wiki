from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from redis import Redis
from sqlalchemy.orm import Session

from app.clients.openai_client import OpenAIClient
from app.clients.storage import MemoryStorage, build_metadata
from app.core.errors import ConflictError, InvalidDecisionDateError, InvalidExtractionError, NotFoundError, UnparsableMemoryDocumentError
from app.domain.memory import (
    DecisionEntityKey,
    DecisionEntityRole,
    DecisionKind,
    EntityKind,
    MemoryDocumentParseError,
    TaskState,
    build_decision_identity,
    build_decision_path,
    build_decision_title,
    build_entity_path,
    build_task_path,
    create_document,
    merge_documents,
    normalize_name,
    normalize_task_title,
    parse_document,
    render_document,
    with_content_type,
)
from app.domain.models import Transcript, TranscriptStatus
from app.services.repositories import JobRepository, TranscriptRepository

logger = logging.getLogger(__name__)


class MemoryPipelineService:
    def __init__(self, *, session: Session, llm: OpenAIClient, storage: MemoryStorage, redis_client: Redis, lock_timeout: int):
        self.session = session
        self.llm = llm
        self.storage = storage
        self.redis = redis_client
        self.lock_timeout = lock_timeout
        self.jobs = JobRepository(session)
        self.transcripts = TranscriptRepository(session)

    def process(self, transcript_id: uuid.UUID, job_id: uuid.UUID) -> None:
        transcript = self.transcripts.get(transcript_id)
        if not transcript:
            raise ValueError(f"Transcript {transcript_id} not found")
        prior_processed = self.transcripts.find_processed_by_hash(transcript.content_hash)
        if prior_processed and prior_processed.id != transcript.id:
            logger.info(
                "Duplicate transcript short-circuited against canonical processed transcript",
                extra={
                    "transcript_id": str(transcript_id),
                    "canonical_transcript_id": str(prior_processed.id),
                    "content_hash": transcript.content_hash,
                },
            )
            self.transcripts.mark_status(transcript_id, TranscriptStatus.processed)
            self.jobs.mark_succeeded(job_id)
            self.session.flush()
            return
        if transcript.status == TranscriptStatus.processed:
            logger.info("Transcript already processed", extra={"transcript_id": str(transcript_id)})
            self.jobs.mark_succeeded(job_id)
            return

        self.transcripts.mark_status(transcript_id, TranscriptStatus.processing)
        self.apply_transcript(transcript)
        self.transcripts.mark_status(transcript_id, TranscriptStatus.processed)
        self.jobs.mark_succeeded(job_id)
        self.session.flush()

    SUPPORT_TEAM_SUFFIXES = (
        " customer support",
        " support team",
        " support",
    )

    def apply_transcript(self, transcript: Transcript, *, namespace: str | None = None, allow_tools: bool = True) -> None:
        extracted = self.llm.extract_memory(transcript.payload, namespace=namespace, allow_tools=allow_tools)
        extracted = self._normalize_extracted_memory(extracted, namespace=namespace)
        self._validate_extraction_payload(extracted, namespace=namespace)
        transcript_id = str(transcript.id)
        fact_timestamp = transcript.ingested_at.astimezone(UTC).isoformat() if transcript.ingested_at else datetime.now(UTC).isoformat()

        for entity in extracted.entities:
            path, content_type = build_entity_path(entity.kind, entity.canonical_name)
            document = create_document(
                title=entity.display_name,
                canonical_name=entity.canonical_name,
                content_type=content_type,
                aliases=entity.aliases,
                transcript_id=transcript_id,
                fact_texts=entity.facts,
                fact_timestamp=fact_timestamp,
            )
            self._merge_and_write(path, document, namespace=namespace, conflict_kind=entity.kind, canonical_name=entity.canonical_name)

        for task in extracted.tasks:
            normalized_title = normalize_task_title(task.title)
            path, content_type = build_task_path(normalized_title, task.status)
            document = create_document(
                title=normalized_title,
                canonical_name=normalized_title,
                content_type=content_type,
                aliases=[],
                transcript_id=transcript_id,
                fact_texts=task.details,
                fact_timestamp=fact_timestamp,
            )
            self._merge_and_write_task(path, task.status, document, namespace=namespace)

        for decision in extracted.decisions:
            related_entities = [
                DecisionEntityKey(kind=entity.kind, canonical_name=entity.canonical_name, role=entity.role)
                for entity in decision.related_entities
            ]
            title = build_decision_title(
                decision.decision_kind,
                decision.subject_canonical_name,
                related_entities,
            )
            canonical_name = build_decision_identity(
                decision.decision_kind,
                decision.subject_kind,
                decision.subject_canonical_name,
                related_entities,
            )
            path, content_type = build_decision_path(
                decision.decision_kind,
                decision.subject_kind,
                decision.subject_canonical_name,
                related_entities,
                decision.occurred_at,
            )
            document = create_document(
                title=title,
                canonical_name=canonical_name,
                content_type=content_type,
                aliases=[],
                transcript_id=transcript_id,
                fact_texts=[decision.summary],
                fact_timestamp=decision.occurred_at.isoformat(),
            )
            self._merge_and_write(path, document, namespace=namespace)

    def _normalize_extracted_memory(self, extracted, *, namespace: str | None):
        company_targets = self._company_reference_targets(extracted.entities, namespace=namespace)
        merged_entities: dict[tuple[EntityKind, str], object] = {}

        for entity in extracted.entities:
            normalized = entity.model_copy(deep=True)
            if normalized.kind is EntityKind.company:
                target = self._resolve_company_target(normalized, company_targets)
                if target:
                    original_name = normalize_name(normalized.canonical_name)
                    normalized.canonical_name = target["canonical_name"]
                    normalized.display_name = target["display_name"]
                    normalized.resolved_against_existing = target["source"] == "existing"
                    normalized.matched_existing_kind = EntityKind.company if normalized.resolved_against_existing else normalized.matched_existing_kind
                    if original_name.casefold() != target["canonical_name"].casefold():
                        normalized.aliases = [*normalized.aliases, original_name]
                        if normalized.display_name.casefold() != original_name.casefold():
                            normalized.aliases.append(normalized.display_name)
            key = (normalized.kind, normalize_name(normalized.canonical_name).casefold())
            prior = merged_entities.get(key)
            if prior is None:
                merged_entities[key] = normalized
                continue
            merged_entities[key] = self._merge_extracted_entities(prior, normalized)

        return extracted.model_copy(
            update={
                "entities": list(merged_entities.values()),
            },
            deep=True,
        )

    def _validate_extraction_payload(self, extracted, *, namespace: str | None) -> None:
        if not extracted.entities and not extracted.tasks and not extracted.decisions:
            raise InvalidExtractionError("Extraction produced no entities, tasks, or decisions")
        self._validate_extracted_entities(extracted.entities, namespace=namespace)
        for task in extracted.tasks:
            if not task.details:
                raise InvalidExtractionError(f"Task '{task.title}' must include at least one detail", {"title": task.title})
            if task.existing_state_seen is not None:
                existing_statuses = self._existing_task_statuses(normalize_task_title(task.title), namespace=namespace)
                if existing_statuses and task.existing_state_seen not in existing_statuses:
                    raise InvalidExtractionError(
                        f"Task '{task.title}' reported stale existing state",
                        {
                            "title": task.title,
                            "reported_state": task.existing_state_seen.value,
                            "actual_states": [status.value for status in existing_statuses],
                        },
                    )
        for decision in extracted.decisions:
            related_entities = [
                DecisionEntityKey(kind=entity.kind, canonical_name=entity.canonical_name, role=entity.role)
                for entity in decision.related_entities
            ]
            self._validate_decision_structure(
                decision.decision_kind,
                decision.subject_kind,
                decision.subject_canonical_name,
                related_entities,
            )
            if decision.related_existing_decision:
                expected_identity = build_decision_identity(
                    decision.decision_kind,
                    decision.subject_kind,
                    decision.subject_canonical_name,
                    related_entities,
                )
                if decision.related_existing_decision != expected_identity:
                    raise InvalidExtractionError(
                        "Decision related_existing_decision must match the deterministic code-owned identity",
                        {
                            "reported_identity": decision.related_existing_decision,
                            "expected_identity": expected_identity,
                        },
                    )

    def _validate_extracted_entities(self, entities, *, namespace: str | None) -> None:
        seen: dict[str, EntityKind] = {}
        for entity in entities:
            canonical = normalize_name(entity.canonical_name)
            if not entity.facts:
                raise InvalidExtractionError(
                    f"Entity '{canonical}' must include at least one fact",
                    {"canonical_name": canonical, "kind": entity.kind.value},
                )
            prior = seen.get(canonical.casefold())
            if prior and prior != entity.kind:
                raise ConflictError(
                    f"Entity '{canonical}' was emitted with conflicting kinds",
                    {"canonical_name": canonical, "existing_kind": prior.value, "incoming_kind": entity.kind.value},
                )
            if entity.resolved_against_existing:
                path, _ = build_entity_path(entity.kind, canonical)
                if not self.storage.path_exists(path, namespace=namespace):
                    raise InvalidExtractionError(
                        f"Entity '{canonical}' claimed an existing canonical record that does not exist",
                        {"canonical_name": canonical, "kind": entity.kind.value},
                    )
                if entity.matched_existing_kind and entity.matched_existing_kind is not entity.kind:
                    raise InvalidExtractionError(
                        f"Entity '{canonical}' reported a mismatched existing kind",
                        {
                            "canonical_name": canonical,
                            "kind": entity.kind.value,
                            "matched_existing_kind": entity.matched_existing_kind.value,
                        },
                    )
            if entity.kind is EntityKind.company and self._is_support_variant(canonical) and not self._has_company_base_target(canonical, entities, namespace):
                raise InvalidExtractionError(
                    f"Company entity '{canonical}' uses a support-context identity without a canonical parent company",
                    {"canonical_name": canonical},
                )
            seen[canonical.casefold()] = entity.kind

    def _company_reference_targets(self, entities, *, namespace: str | None) -> list[dict[str, object]]:
        targets: list[dict[str, object]] = []
        for key in self.storage.list_all_keys(namespace=namespace, prefix="entities/companies/"):
            if not key.endswith(".txt"):
                continue
            try:
                document = self._load_document(key, namespace)
            except (NotFoundError, UnparsableMemoryDocumentError):
                continue
            targets.append(
                {
                    "canonical_name": normalize_name(document.canonical_name),
                    "display_name": document.title,
                    "aliases": [normalize_name(alias) for alias in document.aliases],
                    "source": "existing",
                }
            )
        for entity in entities:
            if entity.kind is not EntityKind.company:
                continue
            targets.append(
                {
                    "canonical_name": normalize_name(entity.canonical_name),
                    "display_name": entity.display_name,
                    "aliases": [normalize_name(alias) for alias in entity.aliases if alias.strip()],
                    "source": "incoming",
                }
            )
        return targets

    def _resolve_company_target(self, entity, targets: list[dict[str, object]]) -> dict[str, object] | None:
        canonical = normalize_name(entity.canonical_name)
        display = normalize_name(entity.display_name)
        for value in (canonical, display):
            exact = self._find_company_target(targets, value)
            if exact:
                if exact["source"] == "incoming" and normalize_name(exact["canonical_name"]).casefold() == canonical.casefold():
                    exact = None
                else:
                    return exact
        for value in (canonical, display):
            base_name = self._strip_support_team_suffix(value)
            if not base_name:
                continue
            target = self._find_company_target(targets, base_name)
            if target:
                return target
        return None

    def _has_company_base_target(self, canonical_name: str, entities, namespace: str | None) -> bool:
        base_name = self._strip_support_team_suffix(canonical_name)
        if not base_name:
            return False
        return self._find_company_target(self._company_reference_targets(entities, namespace=namespace), base_name) is not None

    @staticmethod
    def _merge_extracted_entities(left, right):
        combined_aliases = list(dict.fromkeys([*left.aliases, *right.aliases]))
        combined_facts = list(dict.fromkeys([*left.facts, *right.facts]))
        combined_evidence = [*left.evidence]
        seen_snippets = {item.snippet.casefold() for item in combined_evidence}
        for item in right.evidence:
            if item.snippet.casefold() in seen_snippets:
                continue
            seen_snippets.add(item.snippet.casefold())
            combined_evidence.append(item)
        return left.model_copy(
            update={
                "aliases": combined_aliases,
                "facts": combined_facts,
                "evidence": combined_evidence,
                "resolved_against_existing": left.resolved_against_existing or right.resolved_against_existing,
                "matched_existing_kind": left.matched_existing_kind or right.matched_existing_kind,
            },
            deep=True,
        )

    @staticmethod
    def _find_company_target(targets: list[dict[str, object]], value: str) -> dict[str, object] | None:
        lookup = normalize_name(value).casefold()
        for target in targets:
            candidates = [target["canonical_name"], *target["aliases"]]
            if any(normalize_name(candidate).casefold() == lookup for candidate in candidates):
                return target
        return None

    def _strip_support_team_suffix(self, value: str) -> str | None:
        normalized = normalize_name(value)
        lowered = normalized.casefold()
        for suffix in self.SUPPORT_TEAM_SUFFIXES:
            if lowered.endswith(suffix):
                return normalized[: -len(suffix)].strip()
        return None

    def _is_support_variant(self, value: str) -> bool:
        return self._strip_support_team_suffix(value) is not None

    def _merge_and_write(
        self,
        path: str,
        incoming_document,
        *,
        namespace: str | None,
        conflict_kind: EntityKind | None = None,
        canonical_name: str | None = None,
    ) -> None:
        lock = self.redis.lock(f"memory-lock:{namespace or 'active'}:{path}", timeout=self.lock_timeout, blocking_timeout=self.lock_timeout)
        with lock:
            if conflict_kind and canonical_name:
                self._ensure_entity_path_conflict_free(conflict_kind, canonical_name, namespace)
            source_count = len(incoming_document.source_transcript_ids)
            if self.storage.path_exists(path, namespace=namespace):
                existing_document = self._load_document(path, namespace)
                merged = merge_documents(existing_document, incoming_document)
                source_count = len(merged.source_transcript_ids)
                content = render_document(merged)
            else:
                content = render_document(incoming_document)
            metadata = build_metadata(incoming_document.content_type.value, incoming_document.canonical_name, source_count)
            self.storage.write_text(path, content, metadata, namespace=namespace)

    def _merge_and_write_task(self, path: str, status: TaskState, incoming_document, *, namespace: str | None) -> None:
        opposite_status = TaskState.closed if status is TaskState.open else TaskState.open
        opposite_path, _ = build_task_path(incoming_document.canonical_name, opposite_status)
        lock = self.redis.lock(f"memory-lock:{namespace or 'active'}:{incoming_document.canonical_name}", timeout=self.lock_timeout, blocking_timeout=self.lock_timeout)
        with lock:
            base_document = None
            if self.storage.path_exists(path, namespace=namespace):
                base_document = self._load_document(path, namespace)
            elif self.storage.path_exists(opposite_path, namespace=namespace):
                base_document = self._load_document(opposite_path, namespace)

            final_document = merge_documents(base_document, incoming_document) if base_document else incoming_document
            final_document = with_content_type(final_document, incoming_document.content_type)
            content = render_document(final_document)
            metadata = build_metadata(final_document.content_type.value, final_document.canonical_name, len(final_document.source_transcript_ids))
            self.storage.write_text(path, content, metadata, namespace=namespace)
            if opposite_path != path and self.storage.path_exists(opposite_path, namespace=namespace):
                self.storage.delete_text(opposite_path, namespace=namespace)

    def _load_document(self, path: str, namespace: str | None):
        try:
            existing_content, _ = self.storage.read_text(path, namespace=namespace)
            return parse_document(existing_content)
        except MemoryDocumentParseError as exc:
            raise UnparsableMemoryDocumentError(
                f"Existing memory file '{path}' is not in deterministic format",
                {"path": path, "namespace": namespace or self.storage.get_active_namespace()},
            ) from exc
        except NotFoundError:
            raise

    def _ensure_entity_path_conflict_free(self, incoming_kind: EntityKind, canonical_name: str, namespace: str | None) -> None:
        for other_kind in EntityKind:
            if other_kind is incoming_kind:
                continue
            other_path, _ = build_entity_path(other_kind, canonical_name)
            if self.storage.path_exists(other_path, namespace=namespace):
                raise ConflictError(
                    f"Entity '{canonical_name}' already exists under '{other_kind.value}'",
                    {"canonical_name": canonical_name, "existing_kind": other_kind.value, "incoming_kind": incoming_kind.value},
                )

    def _existing_task_statuses(self, title: str, *, namespace: str | None) -> list[TaskState]:
        statuses: list[TaskState] = []
        for status in (TaskState.open, TaskState.closed):
            path, _ = build_task_path(title, status)
            if self.storage.path_exists(path, namespace=namespace):
                statuses.append(status)
        return statuses

    def _validate_decision_structure(
        self,
        decision_kind: DecisionKind,
        subject_kind: EntityKind,
        subject_canonical_name: str,
        related_entities: list[DecisionEntityKey],
    ) -> None:
        if decision_kind in {DecisionKind.approve_vendor_shortlist, DecisionKind.lock_pilot_date}:
            if subject_kind is not EntityKind.project or related_entities:
                raise InvalidExtractionError(
                    f"Decision '{decision_kind.value}' requires a project subject and no related entities",
                    {"subject_kind": subject_kind.value, "related_entities": [entity.role.value for entity in related_entities]},
                )
            return
        if decision_kind is DecisionKind.expand_pilot_customers:
            if subject_kind is not EntityKind.project:
                raise InvalidExtractionError(
                    "expand_pilot_customers requires a project subject",
                    {"subject_kind": subject_kind.value},
                )
            keep_entities = [entity for entity in related_entities if entity.role is DecisionEntityRole.keep and entity.kind is EntityKind.company]
            add_entities = [entity for entity in related_entities if entity.role is DecisionEntityRole.add and entity.kind is EntityKind.company]
            if len(keep_entities) != 1 or len(add_entities) != 1 or len(related_entities) != 2:
                raise InvalidExtractionError(
                    "expand_pilot_customers requires exactly one keep company and one add company",
                    {"related_entities": [f'{entity.role.value}:{entity.kind.value}:{entity.canonical_name}' for entity in related_entities]},
                )
            return
        if decision_kind is DecisionKind.assign_escalation_owner:
            owner_entities = [entity for entity in related_entities if entity.role is DecisionEntityRole.owner and entity.kind is EntityKind.company]
            if len(owner_entities) != 1 or len(related_entities) != 1:
                raise InvalidExtractionError(
                    "assign_escalation_owner requires exactly one owner company related entity",
                    {"related_entities": [f'{entity.role.value}:{entity.kind.value}:{entity.canonical_name}' for entity in related_entities]},
                )
            return
        raise InvalidExtractionError(
            "Unsupported decision kind",
            {"decision_kind": decision_kind.value, "subject_canonical_name": subject_canonical_name},
        )
