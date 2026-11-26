# F-20 — Android companion application

**Status:** Partial / evolving; consult the Android implementation and its separate spec before treating every planned behaviour as shipped.  
**Evidence:** `android/`, `claudedocs/android-app-spec.md`, `android/docs/spec.md`, `android/docs/server/server-contract.md`, Android-specific tests and fixtures.

## 1. Problem and context
Users need access to their NotesMCP workspace from a phone. The Android client should use the user's own NotesMCP server rather than independently connecting to every source provider. This keeps provider credentials and synchronization on the server.

## 2. Goals and non-goals
**Goals:** Connect to a configured NotesMCP server; securely store its API key; present core task/notes workflows; provide a responsive native experience; preserve local reads during network loss; make pending offline creates visible.

**Non-goals (v1 design):** Run source connectors on the phone, edit/delete existing records offline, support iOS, or manage multiple NotesMCP servers simultaneously.

## 3. Current design and implementation status
The Android documentation describes a thin client with a local Room database, typed API client, secure key storage, repositories, connectivity monitoring and WorkManager-backed outbox. Offline reading is intended to use cached data; offline creation is queued; editing/deleting existing records is online-only. The detailed Android specification explicitly labels some items as draft/unconfirmed and records wire-contract risks. This document therefore does not claim all described behaviour is implemented or released.

## 4. Requirements and acceptance criteria
- **AND-01:** First launch accepts a server URL and API key and validates server identity and key.
- **AND-02:** API keys are stored using Android Keystore-backed protection.
- **AND-03:** Screens read through repositories and local persistence, not direct network calls.
- **AND-04:** Offline state is visible and cached data displays its last refresh time.
- **AND-05:** Offline creates are marked Pending and replayed safely after reconnect.
- **AND-06:** Offline edits/deletes of server-existing records are disabled unless a future contract explicitly supports them.
- **AND-07:** A revoked key pauses sync and outbox replay while preserving pending creates.
- **AND-08:** Scope and key kind determine which actions are offered.
- **AND-09:** Android UI remains usable with screen readers, large text and one-handed navigation.

## 5. Edge cases and quality
Handle server URL normalization, self-signed TLS, loopback trust, redirect-to-login responses, 429 text responses, mixed error shapes, server timezone mismatch, process death during outbox replay and duplicate create prevention. Never assume OpenAPI response schemas exist for plain-dict endpoints.

## 6. Alternatives and trade-offs
A web wrapper would be cheaper but would not provide the intended native offline experience. A thin native client has more implementation cost but keeps synchronization and provider logic centralized. Offline create-only avoids unsafe replay of edits that may conflict with upstream changes.

## 7. Assumptions and open questions
- Verify current implementation against the Android spec's fixtures and server contract.
- Decide whether certificate pinning or per-server self-signed certificate trust is required.
- Decide when offline edits can be safely enabled using server-side optimistic concurrency and idempotency.
- Confirm release status, supported Android versions and final app-size target.

## 8. Revision history
- 2026-11-26 — Initial specification; deliberately distinguishes design documentation from verified shipped behaviour.
