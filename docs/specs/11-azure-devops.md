# F-11 — Azure DevOps connector

**Status:** Implemented; work-item type and local-only field limitations remain.  
**Evidence:** `sources/azure.py`, `adapters/azure/`, `tests/sources/test_azure_*.py`, `tests/adapters/azure/`.

## 1. Problem and context
Teams track engineering work in Azure Boards. NotesMCP makes Azure work items discoverable beside tasks, notes and GitHub issues while preserving Azure as the source of truth for work-item fields.

## 2. Goals and non-goals
**Goals:** Sync area paths and work items; map title, description, state and tags; support hierarchy and dependency relations; expose source freshness and errors.

**Non-goals:** Support every Azure process template, every work-item type or every custom field in the common model.

## 3. Current behaviour
Azure work items map to items, area paths to projects and System.Tags to tags. New items are created as Task work-item type. Incremental sync uses System.ChangedDate. Done mapping uses work-item state categories. Due dates, snooze, archive and some dependencies are local-cache-only where Azure has no portable equivalent.

## 4. Requirements and acceptance criteria
- **AZ-01:** Initial sync discovers configured area paths and work items.
- **AZ-02:** Incremental sync fetches records changed after the saved checkpoint.
- **AZ-03:** Parent/child and predecessor/successor links map to the normalized hierarchy/dependency model.
- **AZ-04:** Supported writes update Azure before cache state.
- **AZ-05:** Unsupported work-item operations return a clear capability error.
- **AZ-06:** State-category mapping is deterministic for supported process templates.
- **AZ-07:** PATs are stored encrypted and never written to logs.

## 5. Edge cases and quality
Handle custom states, deleted work items, missing parent records, pagination, expired PATs, throttling and concurrent updates. Custom process templates may not follow the default state-category mapping.

## 6. Alternatives and trade-offs
Mapping all new records to Task ensures a predictable default but does not preserve intent for Bugs, User Stories or Epics. A configurable type mapping is more flexible but needs validation against each project's process template.

## 7. Assumptions and open questions
- Decide whether work-item type should be configurable per source/project.
- Decide how custom fields should be surfaced without polluting the normalized model.
- Confirm which relation types can be written back safely.

## 8. Revision history
- 2026-11-26 — Initial specification.
