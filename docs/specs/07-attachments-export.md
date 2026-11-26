# F-07 — Attachments and export

**Status:** Implemented with size/provider constraints.  
**Evidence:** `services/attachments.py`, `services/export.py`, `web/api/attachments.py`, `web/api/export.py`; tests `tests/web/test_attachments.py`, `tests/web/test_export.py`.

## 1. Problem and context
Tasks and notes need supporting files. Users also need a portable way to retrieve their information. Attachment storage and provider-hosted attachments have different access, size and lifecycle constraints.

## 2. Goals and non-goals
**Goals:** Attach and retrieve supported files, preserve metadata, proxy remote attachments only through authorized source access, and export supported NotesMCP data.

**Non-goals:** Full document editing, antivirus guarantees, arbitrary binary indexing, or copying every provider file into NotesMCP.

## 3. Current behaviour
Attachment services and API routes manage local attachment metadata/content and remote attachment access. Export serializes supported NotesMCP data. Provider-backed attachments may remain remote and depend on provider permissions and availability.

## 4. Requirements and acceptance criteria
- **FILE-01:** Upload validates content size and rejects payloads above the configured limit.
- **FILE-02:** Attachment access is authorized against the owning item and caller scope.
- **FILE-03:** Remote attachment proxying validates source ownership and does not accept arbitrary caller-supplied URLs.
- **FILE-04:** Export contains supported items, projects, tags and relationships for the selected scope.
- **FILE-05:** Export failures do not mutate source records.
- **FILE-06:** Deleted or inaccessible upstream attachments are shown as unavailable, not as successful empty files.

## 5. Edge cases and quality
Handle missing content, expired provider URLs, duplicate names, large files, interrupted transfers and untrusted MIME types. Do not render untrusted file names as HTML. Download controls need meaningful accessible labels.

## 6. Alternatives and trade-offs
Copying every remote attachment locally improves availability but increases storage and synchronization complexity. Proxying retains provider access controls but depends on upstream availability. Export is a portability path, not a full backup of credentials or provider-side state.

## 7. Assumptions and open questions
- Document the exact attachment size cap and allowed MIME policy in one canonical place.
- Decide whether exports should include binary attachment payloads or metadata/links only.
- Define retention and purge behaviour for deleted items' local attachments.

## 8. Revision history
- 2026-11-26 — Initial specification.
