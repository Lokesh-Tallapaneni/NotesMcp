# F-02 — Projects, tags and priorities

**Status:** Implemented; provider parity varies  
**Evidence:** `core/models.py`, `services/projects.py`, `services/priorities.py`, `cache/_priorities.py`, adapter mapping modules; tests in `tests/web/test_project_hierarchy.py`, `tests/web/test_tag_management.py`, `tests/web/test_priorities.py`, and adapter conformance suites.

## 1. Problem and context

Users need lightweight ways to group and classify tasks and notes. Projects provide a larger work context; tags provide cross-cutting labels; priorities help decide what deserves attention. These concepts must remain understandable even when a provider has a different model.

## 2. Goals and non-goals

**Goals**
- Create, rename, list and organize projects.
- Support hierarchical projects where the selected backend permits it.
- Attach multiple tags to an item and create tags on demand where supported.
- Support a local priority level without pretending every upstream provider has a native priority field.

**Non-goals**
- Reproduce every provider's project, label, section or area-path feature.
- Guarantee that local-only metadata survives deletion of a provider cache.
- Provide a full project-management suite with resource planning or billing.

## 3. Current behaviour

Project and tag concepts are normalized in the domain model. Provider mappings differ: Todoist supports project hierarchy; Azure maps projects to area paths; GitHub maps projects to milestones; Notion uses a flat Project select; blob storage serializes the NotesMCP model. Priority is a NotesMCP-local field in the current implementation.

## 4. Testable requirements

- **ORG-01:** An item can be assigned to a project or left unassigned.
- **ORG-02:** A project can have a parent where the active backend supports hierarchy; unsupported backends must report the limitation rather than fabricate round-trip support.
- **ORG-03:** An item can have zero or more tags; tag names are resolved consistently in item detail and list views.
- **ORG-04:** Tag creation is idempotent with respect to the backend's uniqueness rules.
- **ORG-05:** Priority changes are persisted and returned by item detail and relevant list views.
- **ORG-06:** Archived projects are excluded from project-selection controls unless the user explicitly requests archived records.
- **ORG-07:** Provider mappings document lossy or synthetic mappings, including Azure area paths, GitHub milestones and Todoist synthetic tags.

## 5. Edge cases and non-functional needs

- Duplicate project or tag names must follow the backend's documented uniqueness rules.
- Renaming a local synthetic tag must not imply that the provider's existing values were updated if no write-through exists.
- A project with children cannot be silently orphaned by an unsupported delete.
- UI labels must distinguish a real provider label from a NotesMCP-derived synthetic tag.

## 6. Alternatives and trade-offs

A single universal project model is easier to query but cannot express every provider's semantics. The chosen normalized model prioritizes common operations and explicitly documents provider-specific gaps. Priority is local because provider priority scales and meanings are not equivalent.

## 7. Assumptions and open questions

- Should priority eventually map to native provider fields where they exist?
- Should the UI expose provider-native sections and area paths separately from NotesMCP tags?
- Decide whether project names should be globally unique or unique only within a source.

## 8. Revision history

- 2026-11-26 — Initial specification.
