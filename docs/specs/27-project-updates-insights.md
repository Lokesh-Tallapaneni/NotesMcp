# F-27 — Project updates and insights

**Status:** Implemented; insight semantics should remain evidence-based.  
**Evidence:** `services/project_updates.py`, `services/insights.py`, `web/api/project_updates.py`, `web/templates/insights.html`; tests `tests/services/test_plans.py`, `tests/web/test_project_updates.py`, `tests/e2e/test_plan_for_today.py`.

## 1. Problem and context
Users need to understand project progress without opening every task. Project updates and insights summarize work state and make changes visible in the project context.

## 2. Goals and non-goals
**Goals:** Record project updates, provide project-level progress and relevant summaries, and link insights to the underlying tasks and changes.

**Non-goals:** Predict project completion with unsupported confidence, replace project-management reporting tools, or generate AI conclusions in the current implementation.

## 3. Current behaviour
Project updates are persisted through a dedicated service and API. Insights and project views aggregate existing item and project data. These are deterministic views over stored records; they should not be described as AI-generated analysis.

## 4. Requirements and acceptance criteria
- **INS-01:** A project update is associated with a valid project and has a stable identifier/timestamp.
- **INS-02:** Project views report counts from the same filters used by their task lists.
- **INS-03:** Empty projects and projects with archived/done tasks have defined states.
- **INS-04:** Insight statements can be traced to the records and calculations that produced them.
- **INS-05:** Updating a project does not mutate its items unless the action explicitly requests it.
- **INS-06:** Access control for updates follows the same project/item scope rules as other writes.

## 5. Edge cases and quality
Handle deleted projects, stale counts, concurrent updates, timezone boundaries and archived items. Do not imply causal or predictive insight from simple aggregation.

## 6. Alternatives and trade-offs
A manual project update captures human context but requires effort. Automatic metrics are current but can miss qualitative progress. Keeping both separate preserves provenance.

## 7. Assumptions and open questions
- Define project update editing/deletion and history retention.
- Decide which metrics belong on the project page versus the global insights page.
- Any future AI summary must cite the underlying items and distinguish inference from facts.

## 8. Revision history
- 2026-11-26 — Initial specification.
