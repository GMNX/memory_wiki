from __future__ import annotations

import json

from fastapi.testclient import TestClient


def test_end_to_end_ingest_duplicate_grep_and_rebuild_flow(test_app):
    with TestClient(test_app) as client:
        payload = {
            "conversation": [
                {
                    "speaker": "alex",
                    "text": "Maya is my sister. Her due date is September 14. I need to buy a yellow baby blanket for Maya.",
                }
            ]
        }

        first_response = client.post("/transcripts", json=payload)
        assert first_response.status_code == 202
        first_body = first_response.json()

        first_transcript = client.get(f"/transcripts/{first_body['transcript_id']}")
        assert first_transcript.status_code == 200
        assert first_transcript.json()["status"] == "processed"

        duplicate_response = client.post("/transcripts", json=payload)
        assert duplicate_response.status_code == 202
        duplicate_body = duplicate_response.json()

        duplicate_transcript = client.get(f"/transcripts/{duplicate_body['transcript_id']}")
        assert duplicate_transcript.status_code == 200
        assert duplicate_transcript.json()["status"] == "processed"

        ls_response = client.get("/memory/ls", params={"path": "entities/users"})
        assert ls_response.status_code == 200
        assert ls_response.json()["entries"] == [{"path": "entities/users/maya", "type": "directory", "size": None, "last_modified": None}]

        cat_response = client.get("/memory/cat", params={"path": "entities/users/maya/profile.txt"})
        assert cat_response.status_code == 200
        content = cat_response.json()["content"]
        assert "Maya is Alex's sister." in content
        assert str(first_body["transcript_id"]) in content
        assert str(duplicate_body["transcript_id"]) not in content

        grep_response = client.get("/memory/grep", params={"path": "tasks/open", "q": "yellow baby blanket"})
        assert grep_response.status_code == 200
        grep_lines = [line for line in grep_response.text.splitlines() if line]
        grep_matches = [json.loads(line) for line in grep_lines]
        assert grep_matches
        assert {match["path"] for match in grep_matches} == {"tasks/open/buy-yellow-baby-blanket-for-maya.txt"}

        rebuild_response = client.post("/admin/memory/rebuild")
        assert rebuild_response.status_code == 202

        rebuild_job = client.get(f"/jobs/{rebuild_response.json()['job_id']}")
        assert rebuild_job.status_code == 200
        assert rebuild_job.json()["status"] == "succeeded"

        post_rebuild_cat = client.get("/memory/cat", params={"path": "entities/users/maya/profile.txt"})
        assert post_rebuild_cat.status_code == 200
        rebuilt_content = post_rebuild_cat.json()["content"]
        assert str(first_body["transcript_id"]) in rebuilt_content
        assert str(duplicate_body["transcript_id"]) not in rebuilt_content
