from fastapi.testclient import TestClient

from app.domain.models import JobStatus, TranscriptStatus


def test_create_and_get_transcript(test_app):
    with TestClient(test_app) as client:
        create_response = client.post("/transcripts", json={"conversation": [{"speaker": "alice", "text": "hello"}]})
        assert create_response.status_code == 202
        transcript_id = create_response.json()["transcript_id"]

        get_response = client.get(f"/transcripts/{transcript_id}")
        assert get_response.status_code == 200
        body = get_response.json()
        assert body["payload"]["conversation"][0]["speaker"] == "alice"
        assert body["status"] == TranscriptStatus.processed.value


def test_admin_rebuild_job_is_queued(test_app):
    with TestClient(test_app) as client:
        client.post("/transcripts", json={"conversation": [{"speaker": "alex", "text": "Maya is my sister and I should buy a yellow blanket."}]})

        response = client.post("/admin/memory/rebuild")
        assert response.status_code == 202
        body = response.json()
        assert body["status"] == "queued"

        job_response = client.get(f"/jobs/{body['job_id']}")
        assert job_response.status_code == 200
        assert job_response.json()["status"] == JobStatus.succeeded.value


def test_invalid_grep_regex_returns_structured_error(test_app):
    with TestClient(test_app) as client:
        response = client.get("/memory/grep", params={"q": "("})
        assert response.status_code == 422
        assert response.json()["code"] == "invalid_query"
