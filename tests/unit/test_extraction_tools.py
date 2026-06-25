from app.domain.memory import (
    DecisionEntityKey,
    DecisionEntityRole,
    DecisionKind,
    EntityKind,
    MemoryType,
    TaskState,
    build_decision_identity,
    create_document,
    render_document,
)
from app.services.extraction_tools import ExtractionToolService


class StubStorage:
    def __init__(self):
        self.files = {}

    def list_all_keys(self, *, namespace=None, prefix=""):
        return sorted([key for key in self.files if key.startswith(prefix)])

    def read_text(self, path, namespace=None):
        content, metadata = self.files[path]
        return content, type("Info", (), {"path": path, "metadata": metadata, "size": len(content), "last_modified": None})

    def path_exists(self, path, namespace=None):
        return path in self.files


def _store_document(storage: StubStorage, path: str, document) -> None:
    storage.files[path] = (
        render_document(document),
        {"entity-type": document.content_type.value, "canonical-name": document.canonical_name},
    )


def test_lookup_canonical_entities_matches_exact_alias_and_name():
    storage = StubStorage()
    _store_document(
        storage,
        "entities/companies/helios-bioworks/notes.txt",
        create_document(
            title="Helios Bioworks",
            canonical_name="Helios Bioworks",
            content_type=MemoryType.company,
            aliases=["Helios"],
            transcript_id="tx-1",
            fact_texts=["Helios Bioworks is the customer account."],
            fact_timestamp="2026-06-25T00:00:00+00:00",
        ),
    )
    service = ExtractionToolService(storage)

    result = service.lookup_canonical_entities(type("Args", (), {"names": ["Helios", "Helios Bioworks"]})(), namespace=None)

    assert result["results"][0]["matches"][0]["canonical_name"] == "Helios Bioworks"
    assert result["results"][1]["matches"][0]["kind"] == "company"


def test_get_existing_task_state_returns_closed_path():
    storage = StubStorage()
    _store_document(
        storage,
        "tasks/closed/prepare-launch.txt",
        create_document(
            title="Prepare launch",
            canonical_name="Prepare launch",
            content_type=MemoryType.task_closed,
            aliases=[],
            transcript_id="tx-2",
            fact_texts=["Prepare launch was completed after QA sign-off."],
            fact_timestamp="2026-06-26T00:00:00+00:00",
        ),
    )
    service = ExtractionToolService(storage)

    result = service.get_existing_task_state(type("Args", (), {"title": "Prepare launch"})(), namespace=None)

    assert result["exists"] is True
    assert result["canonical_state"] == TaskState.closed.value
    assert result["states"][0]["path"] == "tasks/closed/prepare-launch.txt"


def test_get_decision_history_uses_deterministic_subject_identity():
    storage = StubStorage()
    identity = build_decision_identity(DecisionKind.approve_vendor_shortlist, EntityKind.project, "Project Quasar Ridge", [])
    _store_document(
        storage,
        "decisions/2026/project-project-quasar-ridge-approve-vendor-shortlist.txt",
        create_document(
            title="Project Quasar Ridge - Approve vendor shortlist",
            canonical_name=identity,
            content_type=MemoryType.decision,
            aliases=[],
            transcript_id="tx-3",
            fact_texts=["Vendor shortlist was approved for Project Quasar Ridge."],
            fact_timestamp="2026-06-27",
        ),
    )
    service = ExtractionToolService(storage)

    args = type(
        "Args",
        (),
        {
            "decision_kind": DecisionKind.approve_vendor_shortlist,
            "subject_kind": EntityKind.project,
            "subject_canonical_name": "Project Quasar Ridge",
            "date_from": None,
            "date_to": None,
        },
    )()
    result = service.get_decision_history(args, namespace=None)

    assert result["count"] == 1
    assert result["results"][0]["canonical_name"] == identity
