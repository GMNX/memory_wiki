from __future__ import annotations

import enum
import hashlib
import re
from dataclasses import replace
from dataclasses import dataclass, field
from datetime import UTC, date, datetime


class EntityKind(str, enum.Enum):
    user = "user"
    project = "project"
    company = "company"


class TaskState(str, enum.Enum):
    open = "open"
    closed = "closed"


class DecisionKind(str, enum.Enum):
    approve_vendor_shortlist = "approve_vendor_shortlist"
    lock_pilot_date = "lock_pilot_date"
    expand_pilot_customers = "expand_pilot_customers"
    assign_escalation_owner = "assign_escalation_owner"


class DecisionEntityRole(str, enum.Enum):
    keep = "keep"
    add = "add"
    owner = "owner"


class MemoryType(str, enum.Enum):
    user = "user"
    project = "project"
    company = "company"
    task_open = "task_open"
    task_closed = "task_closed"
    decision = "decision"


DOCUMENT_VERSION = 2
HEADER_KEYS = {
    "Memory-Wiki-Version",
    "Title",
    "Canonical-Name",
    "Type",
    "Aliases",
    "Last-Updated",
    "Source-Transcript-IDs",
}
CURRENT_SUMMARY = "Current Summary"
CHRONOLOGICAL_FACTS = "Chronological Facts"
HISTORY = "History"
SNAPSHOT_START = "<<<SNAPSHOT "
SNAPSHOT_END = "SNAPSHOT>>>"
FACT_PATTERN = re.compile(
    r"^- \[(?P<timestamp>[^\]]+)\] \[transcript:(?P<transcript_id>[^\]]+)\] \[fingerprint:(?P<fingerprint>[^\]]+)\] (?P<text>.+)$"
)


@dataclass(slots=True)
class FactRecord:
    timestamp: str
    transcript_id: str
    text: str
    fingerprint: str


@dataclass(slots=True)
class HistorySnapshot:
    captured_at: str
    content: str


@dataclass(slots=True)
class MemoryDocument:
    title: str
    canonical_name: str
    content_type: MemoryType
    aliases: list[str]
    last_updated: str
    source_transcript_ids: list[str]
    current_summary: list[str]
    chronological_facts: list[FactRecord]
    history_snapshots: list[HistorySnapshot] = field(default_factory=list)
    version: int = DOCUMENT_VERSION


class MemoryDocumentParseError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class DecisionEntityKey:
    kind: EntityKind
    canonical_name: str
    role: DecisionEntityRole


def slugify(value: str) -> str:
    normalized = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
    return normalized or "unknown"


def normalize_name(value: str) -> str:
    normalized = " ".join(value.strip().split())
    if not normalized:
        raise ValueError("Canonical name cannot be empty")
    return normalized


def normalize_task_title(value: str) -> str:
    normalized = normalize_name(value)
    tokens = normalized.split()
    filtered = [token for token in tokens if token.casefold() not in {"a", "an", "the"}]
    return " ".join(filtered) if filtered else normalized


def normalize_aliases(values: list[str]) -> list[str]:
    seen: set[str] = set()
    aliases: list[str] = []
    for value in values:
        normalized = " ".join(value.strip().split())
        if not normalized:
            continue
        lowered = normalized.casefold()
        if lowered in seen:
            continue
        seen.add(lowered)
        aliases.append(normalized)
    return aliases


def fact_fingerprint(text: str) -> str:
    canonical = " ".join(text.strip().split()).casefold()
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def normalize_fact_texts(texts: list[str]) -> list[str]:
    seen: set[str] = set()
    normalized: list[str] = []
    for text in texts:
        value = " ".join(text.strip().split())
        if not value:
            continue
        fingerprint = fact_fingerprint(value)
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        normalized.append(value)
    return normalized


def build_entity_path(kind: EntityKind, canonical_name: str) -> tuple[str, MemoryType]:
    slug = slugify(canonical_name)
    mapping = {
        EntityKind.user: (f"entities/users/{slug}/profile.txt", MemoryType.user),
        EntityKind.project: (f"entities/projects/{slug}/timeline.txt", MemoryType.project),
        EntityKind.company: (f"entities/companies/{slug}/notes.txt", MemoryType.company),
    }
    return mapping[kind]


def build_task_path(title: str, status: TaskState) -> tuple[str, MemoryType]:
    slug = slugify(normalize_task_title(title))
    if status is TaskState.closed:
        return f"tasks/closed/{slug}.txt", MemoryType.task_closed
    return f"tasks/open/{slug}.txt", MemoryType.task_open


def normalize_decision_entities(related_entities: list[DecisionEntityKey]) -> list[DecisionEntityKey]:
    normalized = [
        DecisionEntityKey(
            kind=entity.kind,
            canonical_name=normalize_name(entity.canonical_name),
            role=entity.role,
        )
        for entity in related_entities
    ]
    return sorted(normalized, key=lambda item: (item.role.value, item.kind.value, item.canonical_name.casefold()))


def _serialize_decision_related_entities(related_entities: list[DecisionEntityKey]) -> str:
    if not related_entities:
        return "-"
    return "|".join(f"{entity.role.value}:{entity.kind.value}:{entity.canonical_name}" for entity in normalize_decision_entities(related_entities))


def parse_decision_identity(identity: str) -> tuple[DecisionKind, EntityKind, str, list[DecisionEntityKey]]:
    parts = identity.split("::", 3)
    if len(parts) != 4:
        raise ValueError("Invalid decision identity")
    decision_kind = DecisionKind(parts[0])
    subject_kind = EntityKind(parts[1])
    subject_name = normalize_name(parts[2])
    related_entities: list[DecisionEntityKey] = []
    if parts[3] != "-":
        for entry in parts[3].split("|"):
            role, kind, canonical_name = entry.split(":", 2)
            related_entities.append(
                DecisionEntityKey(
                    kind=EntityKind(kind),
                    canonical_name=normalize_name(canonical_name),
                    role=DecisionEntityRole(role),
                )
            )
    return decision_kind, subject_kind, subject_name, related_entities


def build_decision_identity(
    decision_kind: DecisionKind,
    subject_kind: EntityKind,
    subject_canonical_name: str,
    related_entities: list[DecisionEntityKey],
) -> str:
    subject = normalize_name(subject_canonical_name)
    related_blob = _serialize_decision_related_entities(related_entities)
    return f"{decision_kind.value}::{subject_kind.value}::{subject}::{related_blob}"


def _find_related_entity(related_entities: list[DecisionEntityKey], role: DecisionEntityRole) -> DecisionEntityKey:
    matches = [entity for entity in normalize_decision_entities(related_entities) if entity.role is role]
    if len(matches) != 1:
        raise ValueError(f"Decision kind requires exactly one related entity with role '{role.value}'")
    return matches[0]


def build_decision_title(
    decision_kind: DecisionKind,
    subject_canonical_name: str,
    related_entities: list[DecisionEntityKey],
) -> str:
    subject = normalize_name(subject_canonical_name)
    if decision_kind is DecisionKind.approve_vendor_shortlist:
        return f"{subject} - Approve vendor shortlist"
    if decision_kind is DecisionKind.lock_pilot_date:
        return f"{subject} - Lock pilot date"
    if decision_kind is DecisionKind.expand_pilot_customers:
        keep_entity = _find_related_entity(related_entities, DecisionEntityRole.keep)
        add_entity = _find_related_entity(related_entities, DecisionEntityRole.add)
        return f"{subject} - Keep {keep_entity.canonical_name} and add {add_entity.canonical_name} to the pilot"
    if decision_kind is DecisionKind.assign_escalation_owner:
        owner_entity = _find_related_entity(related_entities, DecisionEntityRole.owner)
        return f"{subject} - Assign {owner_entity.canonical_name} as escalation owner"
    raise ValueError(f"Unsupported decision kind '{decision_kind.value}'")


def build_decision_path(
    decision_kind: DecisionKind,
    subject_kind: EntityKind,
    subject_canonical_name: str,
    related_entities: list[DecisionEntityKey],
    occurred_at: date,
) -> tuple[str, MemoryType]:
    subject_slug = slugify(subject_canonical_name)
    prefix = f"{subject_kind.value}-{subject_slug}"
    if decision_kind is DecisionKind.approve_vendor_shortlist:
        slug = f"{prefix}-approve-vendor-shortlist"
    elif decision_kind is DecisionKind.lock_pilot_date:
        slug = f"{prefix}-lock-pilot-date"
    elif decision_kind is DecisionKind.expand_pilot_customers:
        keep_entity = _find_related_entity(related_entities, DecisionEntityRole.keep)
        add_entity = _find_related_entity(related_entities, DecisionEntityRole.add)
        slug = f"{prefix}-keep-{slugify(keep_entity.canonical_name)}-add-{slugify(add_entity.canonical_name)}-pilot"
    elif decision_kind is DecisionKind.assign_escalation_owner:
        owner_entity = _find_related_entity(related_entities, DecisionEntityRole.owner)
        slug = f"{prefix}-assign-escalation-owner-{slugify(owner_entity.canonical_name)}"
    else:
        raise ValueError(f"Unsupported decision kind '{decision_kind.value}'")
    return f"decisions/{occurred_at.year}/{slug}.txt", MemoryType.decision


def with_content_type(document: MemoryDocument, content_type: MemoryType) -> MemoryDocument:
    return replace(document, content_type=content_type)


def build_current_summary(facts: list[FactRecord], limit: int = 10) -> list[str]:
    seen: set[str] = set()
    summary: list[str] = []
    for fact in sorted(facts, key=lambda item: item.timestamp, reverse=True):
        if fact.fingerprint in seen:
            continue
        seen.add(fact.fingerprint)
        summary.append(fact.text)
        if len(summary) >= limit:
            break
    return summary


def create_document(
    *,
    title: str,
    canonical_name: str,
    content_type: MemoryType,
    aliases: list[str],
    transcript_id: str,
    fact_texts: list[str],
    fact_timestamp: str,
) -> MemoryDocument:
    canonical = normalize_name(canonical_name)
    normalized_aliases = normalize_aliases(aliases)
    facts = [
        FactRecord(
            timestamp=fact_timestamp,
            transcript_id=transcript_id,
            text=text,
            fingerprint=fact_fingerprint(text),
        )
        for text in normalize_fact_texts(fact_texts)
    ]
    return MemoryDocument(
        title=normalize_name(title),
        canonical_name=canonical,
        content_type=content_type,
        aliases=normalized_aliases,
        last_updated=datetime.now(UTC).isoformat(),
        source_transcript_ids=[transcript_id],
        current_summary=build_current_summary(facts),
        chronological_facts=sorted(facts, key=lambda item: item.timestamp),
        history_snapshots=[],
    )


def merge_documents(existing: MemoryDocument, incoming: MemoryDocument) -> MemoryDocument:
    merged_map: dict[tuple[str, str], FactRecord] = {
        (fact.transcript_id, fact.fingerprint): fact for fact in existing.chronological_facts
    }
    for fact in incoming.chronological_facts:
        merged_map.setdefault((fact.transcript_id, fact.fingerprint), fact)

    merged_facts = sorted(
        merged_map.values(),
        key=lambda item: (item.timestamp, item.transcript_id, item.text.casefold()),
    )
    source_ids = list(dict.fromkeys(existing.source_transcript_ids + incoming.source_transcript_ids))
    aliases = normalize_aliases(existing.aliases + incoming.aliases)
    snapshot = HistorySnapshot(
        captured_at=datetime.now(UTC).isoformat(),
        content=render_document(existing, include_history=False).rstrip(),
    )
    return MemoryDocument(
        title=existing.title,
        canonical_name=existing.canonical_name,
        content_type=existing.content_type,
        aliases=aliases,
        last_updated=datetime.now(UTC).isoformat(),
        source_transcript_ids=source_ids,
        current_summary=build_current_summary(merged_facts),
        chronological_facts=merged_facts,
        history_snapshots=[snapshot, *existing.history_snapshots],
    )


def render_document(document: MemoryDocument, *, include_history: bool = True) -> str:
    lines = [
        f"Memory-Wiki-Version: {document.version}",
        f"Title: {document.title}",
        f"Canonical-Name: {document.canonical_name}",
        f"Type: {document.content_type.value}",
        f"Aliases: {', '.join(document.aliases) if document.aliases else '-'}",
        f"Last-Updated: {document.last_updated}",
        f"Source-Transcript-IDs: {', '.join(document.source_transcript_ids) if document.source_transcript_ids else '-'}",
        "",
        CURRENT_SUMMARY,
        "---------------",
    ]
    lines.extend(f"- {line}" for line in document.current_summary)
    lines.extend(["", CHRONOLOGICAL_FACTS, "-------------------"])
    lines.extend(
        f"- [{fact.timestamp}] [transcript:{fact.transcript_id}] [fingerprint:{fact.fingerprint}] {fact.text}"
        for fact in document.chronological_facts
    )
    if include_history:
        lines.extend(["", HISTORY, "-------"])
        for snapshot in document.history_snapshots:
            lines.append(f"{SNAPSHOT_START}{snapshot.captured_at}")
            lines.extend(snapshot.content.splitlines())
            lines.append(SNAPSHOT_END)
    return "\n".join(lines).rstrip() + "\n"


def parse_document(content: str) -> MemoryDocument:
    lines = content.splitlines()
    headers: dict[str, str] = {}
    index = 0
    while index < len(lines) and lines[index].strip():
        line = lines[index]
        if ":" not in line:
            raise MemoryDocumentParseError("Invalid document header")
        key, value = line.split(":", 1)
        key = key.strip()
        if key not in HEADER_KEYS:
            raise MemoryDocumentParseError(f"Unexpected header '{key}'")
        headers[key] = value.strip()
        index += 1

    if int(headers.get("Memory-Wiki-Version", "0")) != DOCUMENT_VERSION:
        raise MemoryDocumentParseError("Unsupported memory document version")

    while index < len(lines) and not lines[index].strip():
        index += 1

    def expect_section(name: str, underline: str) -> None:
        nonlocal index
        if index >= len(lines) or lines[index] != name:
            raise MemoryDocumentParseError(f"Missing section '{name}'")
        index += 1
        if index >= len(lines) or lines[index] != underline:
            raise MemoryDocumentParseError(f"Missing underline for section '{name}'")
        index += 1

    expect_section(CURRENT_SUMMARY, "---------------")
    summary: list[str] = []
    while index < len(lines) and lines[index] != CHRONOLOGICAL_FACTS:
        if lines[index].startswith("- "):
            summary.append(lines[index][2:])
        elif lines[index].strip():
            raise MemoryDocumentParseError("Invalid current summary line")
        index += 1

    expect_section(CHRONOLOGICAL_FACTS, "-------------------")
    facts: list[FactRecord] = []
    while index < len(lines) and lines[index] != HISTORY:
        line = lines[index]
        if line.strip():
            match = FACT_PATTERN.match(line)
            if not match:
                raise MemoryDocumentParseError("Invalid chronological fact line")
            facts.append(
                FactRecord(
                    timestamp=match.group("timestamp"),
                    transcript_id=match.group("transcript_id"),
                    fingerprint=match.group("fingerprint"),
                    text=match.group("text"),
                )
            )
        index += 1

    history_snapshots: list[HistorySnapshot] = []
    if index < len(lines):
        expect_section(HISTORY, "-------")
        while index < len(lines):
            line = lines[index]
            if not line:
                index += 1
                continue
            if not line.startswith(SNAPSHOT_START):
                raise MemoryDocumentParseError("Invalid history snapshot start")
            captured_at = line[len(SNAPSHOT_START) :]
            index += 1
            snapshot_lines: list[str] = []
            while index < len(lines) and lines[index] != SNAPSHOT_END:
                snapshot_lines.append(lines[index])
                index += 1
            if index >= len(lines):
                raise MemoryDocumentParseError("Unterminated history snapshot")
            history_snapshots.append(HistorySnapshot(captured_at=captured_at, content="\n".join(snapshot_lines).rstrip()))
            index += 1

    aliases = [] if headers.get("Aliases", "-") == "-" else [item.strip() for item in headers["Aliases"].split(",")]
    source_ids = (
        [] if headers.get("Source-Transcript-IDs", "-") == "-" else [item.strip() for item in headers["Source-Transcript-IDs"].split(",")]
    )
    return MemoryDocument(
        version=DOCUMENT_VERSION,
        title=headers["Title"],
        canonical_name=headers["Canonical-Name"],
        content_type=MemoryType(headers["Type"]),
        aliases=aliases,
        last_updated=headers["Last-Updated"],
        source_transcript_ids=source_ids,
        current_summary=summary,
        chronological_facts=facts,
        history_snapshots=history_snapshots,
    )
