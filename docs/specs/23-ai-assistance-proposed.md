# F-23 — Context-aware AI assistance in NotesMCP

**Status:** Proposed; not implemented in the reviewed baseline.  
**Related capabilities:** unified search, item relationships, MCP context, agent messaging.

## 1. Problem and context
Users collect information across notes, tasks, projects and providers, but still have to manually find relevant context and rewrite or summarize it. A built-in AI assistant should work where the information lives and use NotesMCP's unified information model rather than requiring users to paste context into a separate chatbot.

## 2. Goals and non-goals
**Goals**
- Offer contextual actions in the note/task editor: rewrite, summarize, explain, extract tasks, clarify, expand and change tone.
- Retrieve related items and source context with provenance.
- Let the user preview and accept generated changes.
- Keep provider writes and destructive actions behind explicit authorization.

**Non-goals**
- Train or host a foundation model as part of NotesMCP.
- Automatically overwrite user content without confirmation.
- Treat AI-inferred relationships or facts as verified.
- Replace the existing MCP interface or agent messaging.

## 3. Proposed scope and user flow
A user selects text or opens an item and invokes an AI action. NotesMCP builds a context package from the current item, linked entities, project, relevant search results and selected provider records. The model returns a proposed change with a short explanation and source references. The user can insert, replace, create a linked task or discard it.

## 4. Testable requirements
- **AI-01:** Every generation request identifies the source item and the context entities included.
- **AI-02:** The UI shows which records were used and their source/freshness.
- **AI-03:** Generated edits are previews until the user accepts them.
- **AI-04:** Accepting a rewrite updates only the selected field and uses optimistic concurrency.
- **AI-05:** Extracted tasks are drafts until the user confirms creation.
- **AI-06:** AI-inferred relationships are stored as suggestions with provenance and confidence, never as confirmed user links by default.
- **AI-07:** Users can exclude sources or linked records from context.
- **AI-08:** Provider write actions require the same source permission and approval rules as manual writes.
- **AI-09:** A request failure, timeout or model quota error preserves the original content.
- **AI-10:** The user can inspect and delete AI interaction history according to a documented retention policy.

## 5. Edge cases and non-functional needs
Handle prompt injection in imported documents, conflicting source facts, stale context, very large notes, unsupported languages, model refusal, provider rate limits and model outages. Do not send credentials or unrelated private records to a model. Clearly label generated content. Support keyboard and screen-reader access to preview/diff controls.

## 6. Proposed solution and alternatives
**Recommended:** an AI service boundary with pluggable model providers, retrieval through existing NotesMCP search/graph services, structured action outputs and a confirmation step.

Alternatives:
- A standalone chatbot is simpler but duplicates context selection and editor workflow.
- Direct client-to-model calls expose provider credentials and fragment policy enforcement.
- Fully autonomous editing is faster but creates unacceptable risk for personal data and provider records.

## 7. Assumptions and open questions
- Which model providers and local models must be supported?
- Should users bring their own API keys, use a hosted service, or both?
- What context budget and retention policy are acceptable?
- Which AI actions are safe for one-click execution?
- Is generation available in offline/local-only mode?
- Define latency and cost budgets after selecting model providers.

## 8. Revision history
- 2026-11-26 — Proposed specification based on product direction; no implementation claim.
