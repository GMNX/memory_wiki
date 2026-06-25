from datetime import date

from app.clients.storage import normalize_path
from app.domain.memory import (
    DecisionEntityKey,
    DecisionEntityRole,
    DecisionKind,
    EntityKind,
    TaskState,
    build_decision_identity,
    build_decision_path,
    build_entity_path,
    build_task_path,
    normalize_task_title,
    slugify,
)


def test_slugify():
    assert slugify("Alice Johnson") == "alice-johnson"


def test_entity_path():
    path, content_type = build_entity_path(EntityKind.user, "Alice Johnson")
    assert path == "entities/users/alice-johnson/profile.txt"
    assert content_type.value == "user"


def test_task_path():
    path, content_type = build_task_path("Prepare launch", TaskState.open)
    assert path == "tasks/open/prepare-launch.txt"
    assert content_type.value == "task_open"


def test_decision_path():
    path, content_type = build_decision_path(
        DecisionKind.approve_vendor_shortlist,
        EntityKind.project,
        "Project Quasar Ridge",
        [],
        date(2026, 6, 25),
    )
    assert path == "decisions/2026/project-project-quasar-ridge-approve-vendor-shortlist.txt"
    assert content_type.value == "decision"


def test_decision_identity():
    identity = build_decision_identity(
        DecisionKind.assign_escalation_owner,
        EntityKind.project,
        "Project Quasar Ridge",
        [DecisionEntityKey(kind=EntityKind.company, canonical_name="Helios Bioworks", role=DecisionEntityRole.owner)],
    )
    assert identity == "assign_escalation_owner::project::Project Quasar Ridge::owner:company:Helios Bioworks"


def test_normalize_task_title_strips_articles():
    assert normalize_task_title("Prepare the launch checklist") == "Prepare launch checklist"


def test_expand_pilot_customers_decision_path():
    path, _ = build_decision_path(
        DecisionKind.expand_pilot_customers,
        EntityKind.project,
        "Project Quasar Ridge",
        [
            DecisionEntityKey(kind=EntityKind.company, canonical_name="Redwood Clinics", role=DecisionEntityRole.keep),
            DecisionEntityKey(kind=EntityKind.company, canonical_name="Silver Pine Health", role=DecisionEntityRole.add),
        ],
        date(2026, 6, 27),
    )
    assert path == "decisions/2026/project-project-quasar-ridge-keep-redwood-clinics-add-silver-pine-health-pilot.txt"


def test_normalize_path_rejects_traversal():
    try:
        normalize_path("../secrets")
    except ValueError as exc:
        assert "traversal" in str(exc)
    else:
        raise AssertionError("Expected ValueError")
