# Live Test Report

Executed on `2026-06-25` against the currently running local Docker Compose stack with live OpenAI calls and the active local Postgres, Redis, MinIO, API, and worker services.

## Scope

This live suite covered both the original business transcription use case and a broader personal-memory use case for daily life:

- `GET /health/live` and `GET /health/ready`
- invalid transcript payload rejection
- path traversal rejection for `ls`, `cat`, and `grep`
- business-oriented meeting transcripts:
  - baseline ingest with company, project, task, and decision
  - duplicate ingest of the same baseline transcript
  - support/escalation follow-up
  - customer-expansion and incident-runbook follow-up
  - explicit task-close follow-up
- casual/daily-life transcripts:
  - sibling/family schedule and gift reminders
  - parents/home maintenance notes
  - friend/race/training conversation
  - personal task-close follow-up
- polling through `GET /transcripts/{id}` and `GET /jobs/{id}`
- memory inspection with `ls`, `cat`, and scoped `grep`
- admin rebuild submission, polling, and post-rebuild namespace verification

## Summary

- High-level checks: `26`
- Passed: `26`
- Failed: `0`
- Inconclusive: `0`

This run confirms a strong improvement over the previous broader report.

The currently running stack now behaves correctly for new live ingests across both domains and successfully completes deterministic rebuild on the live containerized stack:

- all `9/9` transcript ingests completed successfully
- duplicate business transcript submission completed safely
- rebuild completed successfully and the active namespace reflects the repaired state
- company listing no longer shows the historical `helios-bioworks-support` / `helios-support` fragment paths
- normalized deterministic decision paths are present for the tested business scenarios
- casual friend/family transcripts produce usable user and task memories

## What Passed

- `GET /health/live` returned `200` with `{"status":"ok"}`.
- `GET /health/ready` returned `200` with `{"status":"ready"}`.
- Invalid top-level transcript bodies were rejected:
  - array body returned `422`
  - scalar body returned `422`
- Path traversal was rejected for:
  - `GET /memory/ls?path=../secret`
  - `GET /memory/cat?path=../secret`
  - `GET /memory/grep?...&path=../secret`
- All business transcripts completed successfully:
  - baseline ingest
  - duplicate baseline ingest
  - support/escalation follow-up
  - customer-expansion follow-up
  - explicit task-close follow-up
- All casual/daily-life transcripts completed successfully:
  - Maya/family reminder transcript
  - Mom/Dad/home-maintenance transcript
  - Jordan/race/training transcript
  - Jordan follow-up task-close transcript
- Duplicate business transcript submission completed with:
  - transcript status `processed`
  - job status `succeeded`
  - no multi-row DB failure
- Current company listing is clean for the tested business namespace and shows only:
  - `entities/companies/helios-bioworks/`
  - `entities/companies/redwood-clinics/`
  - `entities/companies/silver-pine-health/`
- Deterministic decision paths are present:
  - `decisions/2026/project-project-quasar-ridge-approve-vendor-shortlist.txt`
  - `decisions/2026/project-project-quasar-ridge-lock-pilot-date.txt`
  - `decisions/2026/project-project-quasar-ridge-keep-redwood-clinics-add-silver-pine-health-pilot.txt`
  - `decisions/2026/project-project-quasar-ridge-assign-escalation-owner-helios-bioworks.txt`
- Casual user memories are readable and sensible:
  - `entities/users/maya/profile.txt`
  - `entities/users/jordan/profile.txt`
- Casual task memories are created and queryable:
  - open gift reminder for Maya
  - open nursery-painting reminder
  - closed plumber call task
  - closed race-registration-link task
- Closed task headers render `Type: task_closed`.
- Scoped grep remains operational for:
  - business companies
  - casual users
  - casual tasks
- Admin rebuild completed successfully:
  - submitted with `202 Accepted`
  - advanced through queued/running states
  - finished as `succeeded`
  - observed rebuild job: `18eb1fa2-ccf6-440e-86dc-c3d3d59a79ae`
  - observed runtime: about `150s`
- Post-rebuild active namespace verification passed:
  - no company support-fragment subtree present
  - no pre-rebuild open-task slug residue present
  - repaired namespace is what current reads now expose

## Findings

### 1. New live ingest behavior is stable for both business and casual transcripts

This is the most important result from the broader suite.

Observed results:

- all `9` submitted transcripts completed as:
  - transcript status `processed`
  - job status `succeeded`
- the previous failure:
  - `Multiple rows were found when one or none was required`
  was not observed in this run

Impact:

- duplicate transcript processing is now materially safer
- broader coverage no longer breaks immediately on common workflow paths
- daily-life usage appears viable in addition to business meetings

### 2. Company fragmentation is corrected for current active reads

Current `GET /memory/ls?path=entities/companies` returned only:

- `entities/companies/helios-bioworks/`
- `entities/companies/redwood-clinics/`
- `entities/companies/silver-pine-health/`

Notably absent from the active listing:

- `entities/companies/helios-bioworks-support/`
- `entities/companies/helios-support/`

Scoped grep for `Helios support` now resolves into the canonical company file:

- `entities/companies/helios-bioworks/notes.txt`

Impact:

- the primary company fragmentation reported earlier is resolved for current reads
- business grep/list behavior is much easier to reason about

### 3. Structured decision identity is now materially predictable

The current active listing contains deterministic code-owned decision paths for the tested scenarios:

- `project-project-quasar-ridge-approve-vendor-shortlist`
- `project-project-quasar-ridge-lock-pilot-date`
- `project-project-quasar-ridge-keep-redwood-clinics-add-silver-pine-health-pilot`
- `project-project-quasar-ridge-assign-escalation-owner-helios-bioworks`

This is a clear improvement from the earlier conjunction-heavy path drift.

Impact:

- downstream callers can predict the main business decision keys much more reliably
- decision storage is now close to fully code-owned identity for the covered scenarios

### 4. Casual daily-life memory works as a real second use case

Observed successful casual artifacts:

- `entities/users/maya/profile.txt`
- `entities/users/jordan/profile.txt`
- `tasks/open/buy-yellow-baby-blanket-for-maya.txt`
- `tasks/open/help-maya-paint-nursery.txt`
- `tasks/closed/call-plumber.txt`
- `tasks/closed/send-jordan-race-registration-link.txt`

Examples of what landed well:

- Maya as Alex's sister
- Maya's due date
- Jordan as Alex's friend
- Jordan's training/running facts
- gift reminder and race-link task handling

Impact:

- the backend is no longer business-only in practice
- the same core memory model is usable for personal daily activity transcripts

### 5. Deterministic rebuild now completes on the live stack

Observed rebuild behavior in this run:

- `POST /admin/memory/rebuild` returned `202`
- job advanced through `queued` and `running`
- final status was `succeeded`
- verified job:
  - `18eb1fa2-ccf6-440e-86dc-c3d3d59a79ae`
- observed duration:
  - started `2026-06-25T14:18:41.547468Z`
  - finished `2026-06-25T14:21:11.715439Z`

After rebuild, active reads reflected the repaired namespace rather than the older pre-rebuild artifact set.

Impact:

- deterministic replay is now proven end-to-end on the containerized local stack
- namespace repair is no longer only theoretical
- future validation can treat rebuild as a real operational recovery path

## Evidence Snapshot

Business artifacts observed:

- `entities/companies/helios-bioworks/notes.txt`
- `entities/companies/redwood-clinics/notes.txt`
- `entities/companies/silver-pine-health/notes.txt`
- `tasks/closed/prepare-launch-checklist-for-project-quasar-ridge.txt`
- `tasks/closed/draft-pilot-incident-response-runbook-for-project-quasar-ridge.txt`
- `decisions/2026/project-project-quasar-ridge-approve-vendor-shortlist.txt`
- `decisions/2026/project-project-quasar-ridge-lock-pilot-date.txt`
- `decisions/2026/project-project-quasar-ridge-keep-redwood-clinics-add-silver-pine-health-pilot.txt`
- `decisions/2026/project-project-quasar-ridge-assign-escalation-owner-helios-bioworks.txt`

Casual/daily-life artifacts observed:

- `entities/users/maya/profile.txt`
- `entities/users/jordan/profile.txt`
- `tasks/open/buy-yellow-baby-blanket-for-maya.txt`
- `tasks/open/help-maya-paint-nursery.txt`
- `tasks/closed/call-plumber.txt`
- `tasks/closed/send-jordan-race-registration-link.txt`

Repair evidence observed:

- rebuild job `18eb1fa2-ccf6-440e-86dc-c3d3d59a79ae` finished `succeeded`
- active company listing contains no support-fragment subtree
- previous open-task slug residue is absent from the active `tasks/open` listing

## Residual Notes

The current live stack looks solid for broader local evaluation, but a few operational notes still matter:

- rebuild is successful, but not fast; observed runtime was roughly `2.5` minutes on the current local stack
- historical failed jobs still exist in database history, which is acceptable for auditability but should not be confused with current runtime health
- personal-memory summaries are useful and correct for the tested inputs, though still intentionally compact rather than highly narrative

## Recommendation

The current running stack is now credible for broader production-style local evaluation.

Recommended next steps:

1. keep extending the live suite with additional daily-life patterns:
   - travel planning
   - household finance reminders
   - recurring habits and appointments
2. add explicit load and soak testing for:
   - repeated duplicate ingests
   - concurrent related transcripts touching the same entity/task set
3. document expected rebuild duration and operational runbook steps in `README.md`

Current assessment:

- **ready for broader functional local evaluation**
- **rebuild and namespace repair now proven on the live stack**
