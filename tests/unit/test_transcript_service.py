from app.services.transcript_service import TranscriptService


def test_hash_is_stable():
    payload = {"conversation": [{"speaker": "alice", "text": "hello"}]}
    first = TranscriptService.compute_hash(payload)
    second = TranscriptService.compute_hash(payload)
    assert first == second

