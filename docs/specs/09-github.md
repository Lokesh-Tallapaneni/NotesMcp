# F-09 — GitHub connector

**Status:** Implemented; mapping has documented local-only fields.  
**Evidence:** `sources/github.py`, `adapters/github/`, `tests/sources/test_github_*.py`, `tests/adapters/github/`.

## 1. Problem and context
Developers track work in GitHub Issues. NotesMCP brings issues into the same task and relationship model as personal notes and other providers, so they can be searched and connected in one workspace.

## 2. Goals and non-goals
**Goals:** Authenticate with a least-privilege token; sync issues, labels and milestones; map issues to items, labels to tags and milestones to projects; support supported writes and webhook updates.

**Non-goals:** Treat pull requests as tasks in the current Issues backend, mirror all GitHub Projects features, or make local-only fields authoritative upstream.

## 3. Current behaviour
The GitHub Issues backend maps issues to items, labels to tags and milestones to projects. SQLite cache supports FTS5. Initial sync pulls labels, milestones and issues; subsequent sync is incremental using the saved sync time. Pull requests are skipped by this backend. Dependencies, snooze, due dates, archive and some hierarchy data may be cache-only. Multi-repository aggregation is supported by the source connector.

## 4. Requirements and acceptance criteria
- **GH-01:** Initial sync imports accessible configured issues and associated labels/milestones.
- **GH-02:** Incremental sync fetches changes since the saved checkpoint and reports partial/error state.
- **GH-03:** Supported NotesMCP writes update GitHub first, then refresh the local cache.
- **GH-04:** API rate-limit exhaustion prevents unnecessary requests and exposes reset metadata.
- **GH-05:** Webhook deliveries are HMAC-SHA256 verified when a secret is configured; absent secret refuses delivery.
- **GH-06:** Duplicate webhook delivery IDs are ignored within the replay window.
- **GH-07:** Unsupported local-only fields are explicitly identified as cache-only.
- **GH-08:** Multi-repository results retain the owning repository and issue identifier.

## 5. Edge cases and quality
Handle deleted issues, pagination, orphaned milestones, API 403/429, webhook replay, missing secret, concurrent upstream edits and token rotation. Never expose PATs in logs or diagnostics.

## 6. Alternatives and trade-offs
GitHub Issues is a natural task store but does not model every NotesMCP field. Cache-only support enables common UI operations but is lost if the cache is rebuilt. Fine-grained PATs are preferred over broad classic scopes.

## 7. Assumptions and open questions
- Confirm whether PRs should become first-class items in the aggregator or remain linked entities.
- Define a backup strategy for cache-only metadata.
- Expand webhook support only after event coverage and signature/replay tests exist.

## 8. Revision history
- 2026-11-26 — Initial specification.
