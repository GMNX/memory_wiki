from __future__ import annotations

import uuid
from datetime import date

from redis import Redis
from sqlalchemy.orm import Session

from app.clients.openai_client import OpenAIClient
from app.clients.storage import MemoryStorage
from app.core.errors import InvalidRebuildNamespaceError
from app.domain.memory import MemoryType, build_decision_path, normalize_task_title, parse_decision_identity, parse_document
from app.services.memory_pipeline import MemoryPipelineService
from app.services.repositories import TranscriptRepository


class MemoryRebuildService:
    def __init__(self, *, session: Session, llm: OpenAIClient, storage: MemoryStorage, redis_client: Redis, lock_timeout: int):
        self.session = session
        self.llm = llm
        self.storage = storage
        self.redis = redis_client
        self.lock_timeout = lock_timeout
        self.transcripts = TranscriptRepository(session)

    def rebuild(self, job_id: uuid.UUID) -> str:
        target_namespace = f"namespaces/rebuild-{job_id}"
        pipeline = MemoryPipelineService(
            session=self.session,
            llm=self.llm,
            storage=self.storage,
            redis_client=self.redis,
            lock_timeout=self.lock_timeout,
        )
        seen_hashes: set[str] = set()
        for transcript in self.transcripts.list_processed_ordered():
            if transcript.content_hash in seen_hashes:
                continue
            seen_hashes.add(transcript.content_hash)
            pipeline.apply_transcript(transcript, namespace=target_namespace, allow_tools=False)

        self._validate_namespace(target_namespace)
        previous_namespace = self.storage.get_active_namespace()
        self.storage.record_namespace_swap(
            job_id=str(job_id),
            previous_namespace=previous_namespace,
            new_namespace=target_namespace,
        )
        self.storage.set_active_namespace(target_namespace)
        return target_namespace

    def _validate_namespace(self, namespace: str) -> None:
        keys = self.storage.list_all_keys(namespace=namespace)
        company_paths: dict[str, str] = {}
        task_identity_to_paths: dict[str, list[str]] = {}
        for key in keys:
            if key.startswith("system/"):
                continue
            content, _ = self.storage.read_text(key, namespace=namespace)
            document = parse_document(content)
            if document.content_type is MemoryType.company:
                company_paths[document.canonical_name.casefold()] = key
            if document.content_type in {MemoryType.task_open, MemoryType.task_closed}:
                identity = normalize_task_title(document.canonical_name).casefold()
                task_identity_to_paths.setdefault(identity, []).append(key)

        for canonical_name, path in company_paths.items():
            if canonical_name.endswith(" support") or canonical_name.endswith(" customer support") or canonical_name.endswith(" support team"):
                raise InvalidRebuildNamespaceError(
                    "Rebuild produced a support-fragment company identity",
                    {"path": path, "canonical_name": canonical_name},
                )

        for identity, paths in task_identity_to_paths.items():
            if len(paths) > 1:
                raise InvalidRebuildNamespaceError(
                    "Rebuild produced duplicate task identities across multiple paths",
                    {"task_identity": identity, "paths": sorted(paths)},
                )

        for key in keys:
            if not key.startswith("decisions/") or not key.endswith(".txt"):
                continue
            content, _ = self.storage.read_text(key, namespace=namespace)
            document = parse_document(content)
            try:
                decision_kind, subject_kind, subject_name, related_entities = parse_decision_identity(document.canonical_name)
            except Exception as exc:
                raise InvalidRebuildNamespaceError(
                    "Decision document canonical name is not parseable",
                    {"path": key, "canonical_name": document.canonical_name},
                ) from exc
            decision_date = self._extract_decision_date(document)
            if not decision_date:
                raise InvalidRebuildNamespaceError(
                    "Decision document does not contain a valid occurred_at date",
                    {"path": key, "canonical_name": document.canonical_name},
                )
            expected_path, _ = build_decision_path(decision_kind, subject_kind, subject_name, related_entities, decision_date)
            if key != expected_path:
                raise InvalidRebuildNamespaceError(
                    "Decision document path does not match deterministic formatter",
                    {"path": key, "expected_path": expected_path, "canonical_name": document.canonical_name},
                )

    @staticmethod
    def _extract_decision_date(document) -> date | None:
        for fact in document.chronological_facts:
            try:
                return date.fromisoformat(fact.timestamp[:10])
            except ValueError:
                continue
        return None
