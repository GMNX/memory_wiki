# Memory Wiki

Memory Wiki is a FastAPI backend that ingests transcript JSON, persists it in PostgreSQL, processes it asynchronously with Celery, extracts durable memories with OpenAI, stores grep-friendly text documents in MinIO, and exposes Unix-style memory navigation APIs.

API ingress is separated from background processing, transcript and job state are durable, object storage is inspectable, and rebuild/repair workflows are explicit.

## Architecture

The runtime is split into six containers:

- `api`: FastAPI HTTP ingress, validation, read APIs, and admin rebuild trigger
- `worker`: Celery worker for transcript processing and rebuild replay
- `postgres`: source of truth for transcripts and processing jobs
- `redis`: Celery broker/backend and distributed lock store
- `minio`: S3-compatible object storage for memory documents
- `minio-init`: one-shot bucket bootstrap

At a high level, the flow is:

1. `POST /transcripts` accepts a raw JSON object and stores it in Postgres.
2. The API creates a processing job row and enqueues a Celery task.
3. The worker loads the transcript, calls OpenAI for bounded extraction, normalizes the result in code, and writes deterministic memory documents to MinIO.
4. Read APIs expose the resulting memory namespace through `ls`, `cat`, and `grep`.

## Core architectural decisions

### FastAPI + Celery instead of in-process background work

Transcript ingestion should return quickly and should not block on LLM latency, object storage writes, or retries. `FastAPI BackgroundTasks` would have been simpler, but they are not a good fit for durable retry behavior or worker isolation. Celery gives us:

- durable queued execution
- retry control
- separation of API latency from LLM/storage latency
- a cleaner operational model for long-running rebuild jobs

### PostgreSQL as the source of truth

Postgres is used for transcripts and jobs because the system needs:

- durable ingest history
- JSON payload storage
- concurrent worker-safe state transitions
- rebuild replay from authoritative transcript history

SQLite would have reduced setup cost, but it would have been a weaker fit for concurrent workers and richer auditability.

### MinIO object storage with plain-text memory files

Memory is stored in MinIO as text documents rather than hidden inside database blobs. That choice was deliberate:

- operators can inspect files directly
- `cat` and `grep` stay useful
- memory artifacts remain debuggable outside the app

This is not the ideal long-term search substrate for a large deployment, but it is a strong fit for a production-style take-home where observability and human inspection matter.

### Deterministic writes, bounded LLM usage

The LLM is used for extraction, not for final storage identity. Write-path decisions are code-owned:

- entity kind normalization
- canonical identity rules
- task state transitions
- decision path generation
- merge behavior
- rebuild replay behavior

This is one of the most important design choices in the project. It keeps the model useful where language understanding helps, but avoids letting it decide file paths or mutate storage structure heuristically.

### Rebuild as a first-class repair mechanism

The system includes `POST /admin/memory/rebuild` because memory artifacts can drift over time if the extraction or normalization logic evolves. Rather than patching arbitrary files in place, rebuild replays transcript history into a fresh namespace and promotes it only after validation passes.

That keeps repair auditable and deterministic.

## Memory layout

The active memory namespace uses these canonical paths:

- `entities/users/{slug}/profile.txt`
- `entities/projects/{slug}/timeline.txt`
- `entities/companies/{slug}/notes.txt`
- `tasks/open/{slug}.txt`
- `tasks/closed/{slug}.txt`
- `decisions/{yyyy}/{slug}.txt`

Each memory file is plain text with stable headers and structured sections. The current document format includes:

- canonical header fields
- `Current Summary`
- `Chronological Facts`
- `History`
- `Source Transcript IDs`

Object metadata is also stored so the backend can expose stable attributes such as entity type, canonical name, updated time, and source count.

## Running locally

1. Copy `.env.example` to `.env`.
2. Set a valid `OPENAI_API_KEY`.
3. Run `docker compose up --build`.

The main services will be available at:

- API: `http://localhost:8000`
- MinIO console: `http://localhost:9001`
- Postgres: `localhost:5432`

## API summary

- `POST /transcripts`
- `GET /transcripts/{id}`
- `GET /jobs/{id}`
- `GET /memory/ls?path=...`
- `GET /memory/cat?path=...`
- `GET /memory/grep?q=...&path=...`
- `GET /health/live`
- `GET /health/ready`
- `POST /admin/memory/rebuild`

## Transcript payload shape

`POST /transcripts` accepts any top-level JSON object. The API does not require one fixed transcript schema, so payloads can contain different field names and nested structures as long as the request body itself is a JSON object.

Accepted examples:

```json
{
  "conversation": [
    {"speaker": "alex", "text": "Maya is my sister."},
    {"speaker": "maya", "text": "My due date is September 14."}
  ]
}
```

```json
{
  "messages": [
    {"role": "user", "content": "Jordan is training for a half marathon."},
    {"role": "assistant", "content": "Remember to send Jordan the registration link."}
  ],
  "source": "chat-export"
}
```

```json
{
  "meeting_id": "mtg-123",
  "turns": [
    {"timestamp": "2026-06-25T10:00:00Z", "speaker": "Dana", "text": "Approve the vendor shortlist."}
  ]
}
```

Rejected examples:

- arrays
- strings
- numbers
- booleans
- `null`

Recommended structure:

- use an array of turn-like items
- include a speaker/role field
- include a plain text field such as `text` or `content`
- keep the transcript content explicit in the payload rather than hiding it inside opaque blobs

The backend can store many transcript shapes, but extraction quality is best when the payload clearly represents conversational turns in readable text.

## Extraction and processing model

The worker pipeline follows a strict split:

1. accept raw transcript JSON from Postgres
2. call OpenAI for structured extraction
3. validate the returned schema
4. normalize entities, tasks, and decisions in code
5. derive canonical storage identities in code
6. merge into deterministic text documents in MinIO

For live ingest, the extraction layer can use read-only backend-aware tool calls so the model can look up current canonical state. Even then, tools are read-only and storage identity remains code-owned.

For rebuild replay, tool-calling is disabled so replay stays deterministic and namespace-local.

## Assumptions

This project makes a few explicit assumptions:

- v1 does not include authentication or authorization.
- transcript payloads are accepted as arbitrary JSON objects rather than a narrow meeting schema.
- OpenAI is the only LLM provider in this implementation.
- transcript history in Postgres is the authoritative source of truth; MinIO memory files are derived state.
- repair should happen through deterministic rebuild, not by hand-editing active objects in place.

## Tradeoffs considered

### Why not store memory only in Postgres?

That would simplify consistency and querying, but it would make memory less inspectable and would move the system away from the assignment's `ls`/`cat`/`grep` spirit. Text-first object storage is a better fit for this problem, even though it is less powerful for large-scale search.

### Why not let the LLM decide routing and merging?

That would reduce application code, but it would also make the system much harder to reason about and repair. Small phrasing changes can create identity drift, ambiguous task names, or fragmented company records. Deterministic code-owned routing is more work up front, but it is safer.

### Why not dedupe transcript rows at the database constraint level?

The system keeps every ingest row for audit history. Duplicate submissions should still be observable, so the implementation short-circuits duplicate processing at the workflow level instead of forbidding duplicate inserts.

### Why not use Elasticsearch or a vector database?

For a real multi-tenant product, I would likely add one or both. For this implementation, that would have added significant operational surface area before the deterministic storage model was correct. The current choice optimizes for transparent debugging first.

### Why Redis locks instead of database row locking for memory files?

The write contention problem is on object paths in MinIO, not just database rows. Redis gives a straightforward distributed locking layer around path-level writes across worker processes.

## Reliability notes

- API ingress returns quickly and does not wait for LLM completion.
- Worker retries isolate transient OpenAI, network, Redis, and storage issues from API availability.
- Duplicate transcript processing short-circuits safely without corrupting memory state.
- Rebuild writes into a fresh namespace and promotes only after validation.
- Historical failed jobs are preserved for audit instead of being erased.

## Testing

Run unit and integration tests with:

```bash
pip install -e .[dev]
pytest
```

For broader local validation, see [LIVE_TEST_REPORT.md](/mnt/59F14CEB0264C0D7/memory_wiki/LIVE_TEST_REPORT.md), which documents live API, worker, MinIO, and rebuild testing against the running Docker Compose stack.

## What I would do with more time

- Add authentication and role-based authorization, especially around admin rebuild operations.
- Introduce richer metrics and tracing export by default, not just scaffolding.
- Add load, soak, and concurrency stress tests around same-entity transcript bursts.
- Improve personal-memory extraction quality for recurring relationships, routines, and softer conversational context.
- Add a secondary search index for faster, more scalable grep-like and faceted retrieval.
- Strengthen schema evolution and migrations for future document-format changes.
- Add an operator-facing job dashboard and rebuild audit views.
- Expand failure injection tests around OpenAI timeouts, MinIO partial outages, and worker restarts.
