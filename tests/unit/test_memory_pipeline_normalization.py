from app.domain.memory import EntityKind, TaskState
from app.core.errors import InvalidExtractionError
from app.services.memory_pipeline import MemoryPipelineService
from app.services.schemas import EvidenceSnippet, ExtractedEntity, ExtractedMemory


class StubStorage:
    def __init__(self):
        self.files = {}

    def list_all_keys(self, *, namespace=None, prefix=""):
        return sorted([key for key in self.files if key.startswith(prefix)])

    def path_exists(self, path, namespace=None):
        return path in self.files


class StubRedis:
    def lock(self, *args, **kwargs):
        raise AssertionError("lock should not be used in normalization unit tests")


class StubLLM:
    def extract_memory(self, payload, *, namespace=None, allow_tools=True):
        raise AssertionError("llm should not be used in normalization unit tests")


def build_pipeline():
    return MemoryPipelineService(
        session=None,
        llm=StubLLM(),
        storage=StubStorage(),
        redis_client=StubRedis(),
        lock_timeout=30,
    )


def test_support_company_collapses_into_parent_company_within_same_extraction_batch():
    pipeline = build_pipeline()
    extracted = ExtractedMemory(
        entities=[
            ExtractedEntity(
                kind=EntityKind.company,
                canonical_name="Helios Bioworks",
                display_name="Helios Bioworks",
                aliases=[],
                facts=["Helios Bioworks is the customer account."],
                evidence=[EvidenceSnippet(snippet="Helios Bioworks is the customer account.")],
            ),
            ExtractedEntity(
                kind=EntityKind.company,
                canonical_name="Helios Bioworks support",
                display_name="Helios Bioworks support",
                aliases=[],
                facts=["Helios Bioworks support owns escalation routing."],
                evidence=[EvidenceSnippet(snippet="Helios Bioworks support owns escalation routing.")],
            ),
        ],
        tasks=[],
        decisions=[],
    )

    normalized = pipeline._normalize_extracted_memory(extracted, namespace=None)

    assert len(normalized.entities) == 1
    entity = normalized.entities[0]
    assert entity.canonical_name == "Helios Bioworks"
    assert "Helios Bioworks support" in entity.aliases
    assert "Helios Bioworks support owns escalation routing." in entity.facts


def test_rebuild_calls_extraction_without_backend_tools():
    class RecordingLLM:
        def __init__(self):
            self.calls = []

        def extract_memory(self, payload, *, namespace=None, allow_tools=True):
            self.calls.append({"namespace": namespace, "allow_tools": allow_tools})
            return ExtractedMemory(entities=[], tasks=[], decisions=[])

    llm = RecordingLLM()
    pipeline = MemoryPipelineService(
        session=None,
        llm=llm,
        storage=StubStorage(),
        redis_client=StubRedis(),
        lock_timeout=30,
    )

    class Transcript:
        id = "tx-1"
        payload = {"conversation": []}
        ingested_at = None

    try:
        pipeline.apply_transcript(Transcript(), namespace="namespaces/rebuild-1", allow_tools=False)
    except Exception:
        pass

    assert llm.calls[0]["allow_tools"] is False
    assert llm.calls[0]["namespace"] == "namespaces/rebuild-1"


def test_support_company_without_parent_is_rejected():
    pipeline = build_pipeline()
    extracted = ExtractedMemory(
        entities=[
            ExtractedEntity(
                kind=EntityKind.company,
                canonical_name="Helios Bioworks support",
                display_name="Helios Bioworks support",
                aliases=[],
                facts=["Helios Bioworks support owns escalation routing."],
                evidence=[EvidenceSnippet(snippet="Helios Bioworks support owns escalation routing.")],
            ),
        ],
        tasks=[],
        decisions=[],
    )

    try:
        pipeline._validate_extraction_payload(extracted, namespace=None)
    except InvalidExtractionError as exc:
        assert "support-context identity" in exc.message
    else:
        raise AssertionError("Expected InvalidExtractionError")
