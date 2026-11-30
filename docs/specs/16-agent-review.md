# F-16 — Agent change review and rules

**Status:** Implemented.  
**Evidence:** `aggregator/agent_rules.py`, `services/agent_rules.py`, `services/inbox.py`, `services/changes.py`, migrations `0015_change_review.sql`, `0019_agent_rules.sql`, `0022_key_kinds.sql`; tests `tests/web/test_agent_rules.py`, `tests/web/test_agent_thread.py`, `tests/production/test_review_correctness.py`, `tests/production/test_review_race.py`.

## 1. Problem and context
AI agents can create or modify personal data. Users need control over which changes apply immediately and which wait for review. Without attribution and a review workflow, an agent can silently change synced records or delete important information.

## 2. Goals and non-goals
**Goals:** Attribute changes to a person or agent; queue selected agent mutations for review; allow authorized Keep/Undo; support configurable agent rules; preserve an audit trail.

**Non-goals:** Review every read operation, sandbox arbitrary agent code, or substitute for provider-side permissions.

## 3. Current behaviour
API keys have read/write/admin scopes and person/agent kinds. Agent changes may be held by rules, queued for review and shown in Review. Person-key changes apply directly and are attributed to the person. Agent rules can hold edits to synced items and deletes/archives. An agent cannot approve its own changes; accept-all is restricted. Review and Activity are distinct views.

## 4. Requirements and acceptance criteria
- **REV-01:** Every mutation records actor identity and request attribution.
- **REV-02:** Agent-kind writes follow configured rules and create review records when held.
- **REV-03:** Person-kind writes are not queued as agent review.
- **REV-04:** Only an authorized person/admin other than the originating agent can accept or revert a change.
- **REV-05:** A stale revert must fail with conflict rather than overwrite a later edit.
- **REV-06:** Accept/Undo operates on the exact selected change IDs.
- **REV-07:** Review counts match the pending review list.
- **REV-08:** Review detail explains field changes in human-readable terms and shows previews for created items.

## 5. Edge cases and quality
Handle deleted items, already-reviewed changes, concurrent changes during review, agent revocation, bulk partial failure and cache/source write failure. Never expose secrets in the review diff. UI actions need clear confirmation for destructive undo operations.

## 6. Alternatives and trade-offs
Immediate application is simpler but removes human oversight. Holding every agent change would make low-risk automation cumbersome. Rules provide selective friction; person/agent key kinds distinguish user-controlled clients from AI agents.

## 7. Assumptions and open questions
- Decide whether review policies should be configurable per source and per operation.
- Define review record retention and audit export.
- Confirm how a source write failure should transition a pending review record.

## 8. Revision history
- 2026-11-26 — Initial specification, incorporating D01 and D02.
