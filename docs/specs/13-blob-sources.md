# F-13 — Dropbox, Amazon S3 and Google Drive blob sources

**Status:** Implemented; concurrency and scale constraints apply.  
**Evidence:** `sources/blob.py`, `adapters/blob/`, `tests/adapters/blob/`, `tests/sources/test_blob_source.py`.

## 1. Problem and context
Some users want their NotesMCP dataset stored in a cloud file service rather than a task-specific SaaS provider. Blob sources store a portable serialized dataset and let NotesMCP operate on a local working cache.

## 2. Goals and non-goals
**Goals:** Support Dropbox, S3 and Google Drive object storage; authenticate using provider credentials; serialize and restore the NotesMCP dataset; maintain a local cache for fast reads and search.

**Non-goals:** Real-time multi-writer collaboration, provider-native task semantics, or large-scale object-database performance.

## 3. Current behaviour
The complete supported dataset is serialized as one JSON blob. Every write uploads the blob; blob sync downloads it. The local SQLite cache provides reads and FTS5. Dropbox uses OAuth refresh tokens, S3 uses Signature Version 4, and Google Drive uses a pre-created file ID with drive.file scope. Concurrent writes are last-writer-wins.

## 4. Requirements and acceptance criteria
- **BLOB-01:** Each provider store reads and writes only the configured object/file.
- **BLOB-02:** OAuth access tokens refresh before expiry where the provider requires it.
- **BLOB-03:** S3 requests are signed with AWS Signature Version 4.
- **BLOB-04:** Serialization round-trips supported items, projects, tags and dependencies.
- **BLOB-05:** Failed uploads do not mark the local state as durably synchronized.
- **BLOB-06:** The UI and docs disclose whole-blob upload and last-writer-wins semantics.
- **BLOB-07:** Credentials are never exposed in diagnostics or logs.

## 5. Edge cases and quality
Handle expired refresh tokens, missing Google Drive file IDs, object not found, oversized blobs, interrupted writes, corrupt JSON and simultaneous writes from two devices. Use provider checksums/ETags where available to detect concurrent modification before overwrite.

## 6. Alternatives and trade-offs
One JSON object is simple and preserves the full domain model, but every mutation rewrites the dataset and concurrent writers can overwrite each other. Per-record objects or a transactional database would scale better but require a more complex storage protocol.

## 7. Assumptions and open questions
- Define a dataset-size threshold beyond which blob storage should warn or refuse.
- Consider conditional writes using ETag/version preconditions.
- Decide whether encrypted client-side blob payloads are required in addition to transport and provider encryption.

## 8. Revision history
- 2026-11-26 — Initial specification.
