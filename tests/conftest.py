from __future__ import annotations

from pathlib import Path
import uuid

import pytest

from app.clients.storage import compile_grep_query, normalize_path
from app.core.app import create_app
from app.core.config import Settings
from app.core.container import build_container
from app.domain.memory import DecisionKind, EntityKind, TaskState
from app.services.memory_pipeline import MemoryPipelineService
from app.services.rebuild_service import MemoryRebuildService
from app.services.repositories import JobRepository, TranscriptRepository
from app.services.schemas import EvidenceSnippet, ExtractedDecision, ExtractedEntity, ExtractedMemory, ExtractedTask


class StubTaskResult:
    def __init__(self, task_id: str):
        self.id = task_id


class _StubLock:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class StubRedis:
    def lock(self, *args, **kwargs):
        del args, kwargs
        return _StubLock()

    def ping(self):
        return True


class InMemoryStorage:
    def __init__(self):
        self.files: dict[str, tuple[str, dict[str, str]]] = {}
        self.active_namespace = ""
        self.namespace_swaps: list[dict[str, str]] = []

    def ensure_bucket(self):
        return None

    def readiness_check(self):
        return None

    def get_active_namespace(self):
        return self.active_namespace

    def set_active_namespace(self, namespace: str):
        self.active_namespace = normalize_path(namespace)

    def record_namespace_swap(self, **kwargs):
        self.namespace_swaps.append(kwargs)

    def _actual_key(self, path: str, namespace: str | None = None) -> str:
        normalized = normalize_path(path)
        resolved_namespace = self.active_namespace if namespace is None else normalize_path(namespace)
        return f"{resolved_namespace}/{normalized}" if resolved_namespace else normalized

    def _strip_namespace(self, key: str, namespace: str | None) -> str:
        resolved_namespace = self.active_namespace if namespace is None else normalize_path(namespace)
        if resolved_namespace and key.startswith(f"{resolved_namespace}/"):
            return key[len(resolved_namespace) + 1 :]
        return key

    def read_text(self, path, namespace=None):
        actual_key = self._actual_key(path, namespace)
        content, metadata = self.files[actual_key]
        logical_path = normalize_path(path)
        return content, type("Info", (), {"path": logical_path, "metadata": metadata, "size": len(content), "last_modified": None})

    def write_text(self, path, content, metadata, namespace=None):
        self.files[self._actual_key(path, namespace)] = (content, metadata)

    def delete_text(self, path, namespace=None):
        self.files.pop(self._actual_key(path, namespace), None)

    def path_exists(self, path, namespace=None):
        return self._actual_key(path, namespace) in self.files

    def list_all_keys(self, *, namespace=None, prefix=""):
        normalized_prefix = normalize_path(prefix)
        resolved_namespace = self.active_namespace if namespace is None else normalize_path(namespace)
        namespace_prefix = f"{resolved_namespace}/" if resolved_namespace else ""
        results: list[str] = []
        for key in sorted(self.files):
            if namespace_prefix:
                if not key.startswith(namespace_prefix):
                    continue
                logical = key[len(namespace_prefix) :]
            else:
                if "/" in key and key.split("/", 1)[0] == "namespaces":
                    continue
                logical = key
            if normalized_prefix and not logical.startswith(normalized_prefix):
                continue
            results.append(logical)
        return results

    def list_tree(self, path, namespace=None):
        normalized = normalize_path(path)
        entries: dict[str, dict] = {}
        for key in self.list_all_keys(namespace=namespace, prefix=normalized):
            remainder = key[len(normalized) :].lstrip("/") if normalized else key
            if not remainder:
                continue
            if "/" in remainder:
                child = remainder.split("/", 1)[0]
                child_path = f"{normalized}/{child}" if normalized else child
                entries[child_path] = {"path": child_path, "type": "directory"}
                continue
            content, _metadata = self.files[self._actual_key(key, namespace)]
            entries[key] = {"path": key, "type": "file", "size": len(content), "last_modified": None}
        return sorted(entries.values(), key=lambda item: item["path"])

    async def stream_grep(self, *, path, regex, max_concurrency, namespace=None):
        del max_concurrency
        normalized_path = normalize_path(path)
        for key in self.list_all_keys(namespace=namespace, prefix=normalized_path):
            content, _ = self.read_text(key, namespace=namespace)
            for line_no, line in enumerate(content.splitlines(), start=1):
                if regex.search(line):
                    yield {"path": key, "line_number": line_no, "line": line}

    async def grep(self, *, path, query, max_concurrency, namespace=None):
        regex = compile_grep_query(query)
        return [item async for item in self.stream_grep(path=path, regex=regex, max_concurrency=max_concurrency, namespace=namespace)]


class StubLLM:
    def extract_memory(self, payload, *, namespace=None, allow_tools=True):
        del namespace, allow_tools
        text = " ".join(str(item.get("text", "")) for item in payload.get("conversation", []))
        evidence = [EvidenceSnippet(snippet=text or "transcript")]
        if "vendor shortlist" in text.lower():
            return ExtractedMemory(
                entities=[
                    ExtractedEntity(
                        kind=EntityKind.user,
                        canonical_name="Dana Mercer",
                        display_name="Dana Mercer",
                        aliases=[],
                        facts=["Dana Mercer is coordinating Project Quasar Ridge."],
                        evidence=evidence,
                    ),
                    ExtractedEntity(
                        kind=EntityKind.project,
                        canonical_name="Project Quasar Ridge",
                        display_name="Project Quasar Ridge",
                        aliases=["Quasar Ridge"],
                        facts=["Project Quasar Ridge is tracking launch readiness and vendor selection."],
                        evidence=evidence,
                    ),
                    ExtractedEntity(
                        kind=EntityKind.company,
                        canonical_name="Helios Bioworks",
                        display_name="Helios Bioworks",
                        aliases=["Helios"],
                        facts=["Helios Bioworks is the customer for Project Quasar Ridge."],
                        evidence=evidence,
                    ),
                ],
                tasks=[
                    ExtractedTask(
                        title="Prepare launch checklist for Project Quasar Ridge",
                        status=TaskState.closed if "closed" in text.lower() else TaskState.open,
                        details=["Prepare the launch checklist for Project Quasar Ridge."],
                        evidence=evidence,
                    )
                ],
                decisions=[
                    ExtractedDecision(
                        decision_kind=DecisionKind.approve_vendor_shortlist,
                        subject_kind=EntityKind.project,
                        subject_canonical_name="Project Quasar Ridge",
                        related_entities=[],
                        summary="Project Quasar Ridge approved the vendor shortlist.",
                        occurred_at=payload.get("decision_date", "2026-06-25"),
                        evidence=evidence,
                    )
                ],
            )
        return ExtractedMemory(
            entities=[
                ExtractedEntity(
                    kind=EntityKind.user,
                    canonical_name="Maya",
                    display_name="Maya",
                    aliases=[],
                    facts=["Maya is Alex's sister.", "Maya's due date is September 14."],
                    evidence=evidence,
                )
            ],
            tasks=[
                ExtractedTask(
                    title="Buy yellow baby blanket for Maya",
                    status=TaskState.closed if "bought" in text.lower() else TaskState.open,
                    details=["Buy a yellow baby blanket for Maya."],
                    evidence=evidence,
                )
            ],
            decisions=[],
        )


class ImmediateCelery:
    def __init__(self, container):
        self.container = container
        self.task_counter = 0

    def _run_transcript_job(self, transcript_id: str, job_id: str):
        session = self.container.session_factory()
        try:
            transcript_repo = TranscriptRepository(session)
            job_repo = JobRepository(session)
            transcript = transcript_repo.get(uuid.UUID(transcript_id))
            job = job_repo.get(uuid.UUID(job_id))
            assert transcript is not None, "Transcript must be committed before task dispatch"
            assert job is not None, "Job must be committed before task dispatch"

            job_repo.mark_running(job.id, celery_task_id=f"task-{self.task_counter}")
            session.commit()

            pipeline = MemoryPipelineService(
                session=session,
                llm=self.container.llm,
                storage=self.container.storage,
                redis_client=self.container.redis,
                lock_timeout=self.container.settings.worker_lock_timeout_seconds,
            )
            pipeline.process(transcript.id, job.id)
            session.commit()
        finally:
            session.close()

    def _run_rebuild_job(self, job_id: str):
        session = self.container.session_factory()
        try:
            job_repo = JobRepository(session)
            job = job_repo.get(uuid.UUID(job_id))
            assert job is not None, "Rebuild job must be committed before task dispatch"

            job_repo.mark_running(job.id, celery_task_id=f"task-{self.task_counter}")
            session.commit()

            rebuild = MemoryRebuildService(
                session=session,
                llm=self.container.llm,
                storage=self.container.storage,
                redis_client=self.container.redis,
                lock_timeout=self.container.settings.worker_lock_timeout_seconds,
            )
            rebuild.rebuild(job.id)
            job_repo.mark_succeeded(job.id)
            session.commit()
        finally:
            session.close()

    def send_task(self, name, kwargs):
        self.task_counter += 1
        task_id = f"task-{self.task_counter}"
        if name == "process_transcript":
            self._run_transcript_job(kwargs["transcript_id"], kwargs["job_id"])
        elif name == "rebuild_memory":
            self._run_rebuild_job(kwargs["job_id"])
        else:
            raise AssertionError(f"Unexpected task name: {name}")
        return StubTaskResult(task_id)


def build_test_app():
    db_path = Path(f"/tmp/memory-wiki-{uuid.uuid4()}.db")
    settings = Settings(
        DATABASE_URL=f"sqlite:///{db_path}",
        REDIS_URL="redis://localhost:6379/0",
        MINIO_ENDPOINT="http://minio:9000",
        MINIO_ACCESS_KEY="x",
        MINIO_SECRET_KEY="x",
        MINIO_BUCKET="memory-wiki-test",
        OPENAI_API_KEY="test",
    )

    def fake_build_container(current_settings):
        container = build_container(current_settings)
        container.redis = StubRedis()
        container.storage = InMemoryStorage()
        container.llm = StubLLM()
        container.celery_app = ImmediateCelery(container)
        return container

    return create_app(settings, container_builder=fake_build_container)


@pytest.fixture
def test_app():
    return build_test_app()
