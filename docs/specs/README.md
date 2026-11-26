# NotesMCP Feature Specifications

**Status:** living specification set  
**Baseline reviewed:** `main` at `7e2b72469054bf9ca1c3365cd7461ae2e4a36f4a` (2026-11-25)  
**Branch:** `docs/feature-specifications`

These specifications describe the product behaviour evidenced in the repository. They are not a claim that every feature is complete. Each document labels its implementation status and separates current behaviour from gaps and future work.

## How to read the status

- **Implemented:** present in the reviewed code and supported by tests or documented runtime behaviour.
- **Partial:** some user-visible or API behaviour exists, but important surfaces or provider behaviours are missing.
- **Proposed:** agreed direction, not implemented in the reviewed baseline.
- **Needs verification:** evidence is insufficient to make a reliable implementation claim.

## Feature catalogue

| ID | Feature | Status | Specification |
|---|---|---|---|
| F-01 | Items, tasks and notes | Implemented | [Items and notes](01-items-tasks-notes.md) |
| F-02 | Projects, tags and priorities | Implemented | [Organization](02-projects-tags-priorities.md) |
| F-03 | Relationships, hierarchy and dependencies | Implemented | [Relationships](03-relationships.md) |
| F-04 | Search and remote discovery | Implemented | [Search](04-search.md) |
| F-05 | Today, Inbox, Review, Tasks and navigation | Implemented | [Workspace and navigation](05-workspace-navigation.md) |
| F-06 | Planning, recurrence, snooze and reminders | Partial by surface/provider | [Time and planning](06-time-planning.md) |
| F-07 | Attachments and data export | Implemented; provider limits apply | [Attachments and export](07-attachments-export.md) |
| F-08 | Multi-source aggregation and unified cache | Implemented | [Aggregation and unified model](08-aggregation.md) |
| F-09 | GitHub source | Implemented | [GitHub connector](09-github.md) |
| F-10 | Todoist source | Implemented | [Todoist connector](10-todoist.md) |
| F-11 | Azure DevOps source | Implemented | [Azure DevOps connector](11-azure-devops.md) |
| F-12 | Notion source | Implemented | [Notion connector](12-notion.md) |
| F-13 | Dropbox, S3 and Google Drive blob sources | Implemented | [Blob sources](13-blob-sources.md) |
| F-14 | MCP interfaces and tool discovery | Implemented | [MCP interface](14-mcp-interface.md) |
| F-15 | Agent-to-agent messaging | Implemented | [Agent messaging](15-agent-messaging.md) |
| F-16 | Agent change review and rules | Implemented | [Agent review and rules](16-agent-review.md) |
| F-17 | Authentication, API keys and access control | Implemented | [Identity and access](17-identity-access.md) |
| F-18 | Credential management | Implemented | [Credential management](18-credentials.md) |
| F-19 | Web application and live updates | Implemented | [Web application](19-web-application.md) |
| F-20 | Android companion | Partial / evolving | [Android application](20-android-app.md) |
| F-21 | Runtime, diagnostics and deployment | Implemented with single-process constraints | [Operations](21-operations.md) |
| F-22 | Webhooks and event delivery | Partial by provider | [Events and webhooks](22-events-webhooks.md) |
| F-23 | Unified AI assistance in the editor | Proposed | [AI assistance](23-ai-assistance-proposed.md) |
| F-24 | Hybrid agent execution control plane | Proposed | [Agent execution](24-agent-execution-proposed.md) |\n| F-25 | Saved views and pins | Implemented | [Saved views and pins](25-saved-views-pins.md) |\n| F-26 | Quick capture, command palette and bulk operations | Implemented | [Capture, palette and bulk](26-capture-palette-bulk.md) |\n| F-27 | Project updates and insights | Implemented | [Project updates and insights](27-project-updates-insights.md) |

## Specification conventions

Every feature document includes:
1. Problem and context
2. Goals, users and non-goals
3. Current behaviour and scope
4. Functional requirements with observable acceptance criteria
5. Error cases and edge conditions
6. Security, privacy, accessibility and platform considerations
7. Design choices, alternatives and trade-offs
8. Assumptions, dependencies and open questions
9. Evidence pointers and revision history

Performance numbers are only stated when supported by an existing contract or test. Targets that need product decisions are marked **TBD**, rather than invented.

## Maintenance rules

- Update the relevant spec in the same pull request as a behaviour-changing feature.
- Keep status and implementation gaps current.
- Add a test or evidence pointer for each changed acceptance criterion.
- Record decisions that change scope or compatibility in the revision history.
- Treat provider-specific mapping limits as part of the connector spec, not as hidden implementation details.

## Repository evidence

The baseline review used the README, source tree, migrations, tests, and existing design notes under `claudedocs/design/`. The feature documents point to the most relevant modules and tests. A passing test suite was not run as part of this documentation review; test paths are evidence of coverage, not a claim of a fresh successful run.
