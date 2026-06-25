from app.domain.memory import MemoryType, create_document, merge_documents, parse_document, render_document


def test_render_and_parse_round_trip():
    document = create_document(
        title="Dana Mercer",
        canonical_name="Dana Mercer",
        content_type=MemoryType.user,
        aliases=["Dana"],
        transcript_id="tx-1",
        fact_texts=["Dana Mercer leads Project Quasar Ridge."],
        fact_timestamp="2026-06-25T00:00:00+00:00",
    )
    rendered = render_document(document)
    parsed = parse_document(rendered)
    assert parsed.canonical_name == "Dana Mercer"
    assert parsed.content_type is MemoryType.user
    assert parsed.chronological_facts[0].text == "Dana Mercer leads Project Quasar Ridge."


def test_merge_preserves_history_and_deduplicates():
    first = create_document(
        title="Project Quasar Ridge",
        canonical_name="Project Quasar Ridge",
        content_type=MemoryType.project,
        aliases=["Quasar Ridge"],
        transcript_id="tx-1",
        fact_texts=["Project Quasar Ridge launches pilot on 2026-08-05."],
        fact_timestamp="2026-06-25T00:00:00+00:00",
    )
    second = create_document(
        title="Project Quasar Ridge",
        canonical_name="Project Quasar Ridge",
        content_type=MemoryType.project,
        aliases=["Quasar Ridge"],
        transcript_id="tx-2",
        fact_texts=[
            "Project Quasar Ridge launches pilot on 2026-08-05.",
            "Project Quasar Ridge moved to 2026-08-12 after security sign-off.",
        ],
        fact_timestamp="2026-06-26T00:00:00+00:00",
    )
    merged = merge_documents(first, second)
    rendered = render_document(merged)
    assert len(merged.history_snapshots) == 1
    assert "History" in rendered
    assert "security sign-off" in rendered
    assert merged.current_summary.count("Project Quasar Ridge launches pilot on 2026-08-05.") == 1
    assert len(merged.chronological_facts) == 3
