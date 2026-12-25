package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.DiffLine
import app.notesmcp.android.domain.model.Priority
import java.time.LocalDate
import java.time.ZoneId
import org.junit.Assert.assertEquals
import org.junit.Test

class ChangeSentencesTest {
    private val india = ZoneId.of("Asia/Kolkata")

    private fun of(op: String, vararg lines: DiffLine) = ChangeSentences.of(op, lines.toList(), india)

    @Test
    fun `a created marker reads as Created and nothing else`() {
        assertEquals(
            listOf(ChangeSentence.Created),
            of("add_item", DiffLine("__created__", null, "Call Sam"), DiffLine("title", null, "Call Sam"))
        )
    }

    @Test
    fun `a synced change reads as what the tool did, and a synced delete says Deleted`() {
        assertEquals(ChangeSentence.Created, ChangeSentences.ofOp("sync_create"))
        assertEquals(ChangeSentence.MarkedDone, ChangeSentences.ofOp("sync_complete"))
        assertEquals(ChangeSentence.Reopened, ChangeSentences.ofOp("sync_reopen"))
        assertEquals(ChangeSentence.Edited, ChangeSentences.ofOp("sync_update"))
        assertEquals(listOf(ChangeSentence.Deleted), of("sync_delete"))
    }

    @Test
    fun `a repeat change says whether it now repeats, and the operation alone says it changed`() {
        val set = DiffLine("repeat", null, "{\"rule\":\"weeks:1\",\"label\":\"Weekly\"}")
        assertEquals(listOf(ChangeSentence.RepeatChanged(true)), of("set_repeat", set))
        assertEquals(listOf(ChangeSentence.RepeatChanged(false)), of("set_repeat", DiffLine("repeat", "x", null)))
        assertEquals(ChangeSentence.RepeatChanged(null), ChangeSentences.ofOp("set_repeat"))
    }

    @Test
    fun `a plan names its day and evening, and clearing it reads as removed`() {
        val evening = DiffLine("plan", null, "{\"day\": \"2026-12-09\", \"evening\": true}")
        assertEquals(
            listOf(ChangeSentence.PlanChanged(LocalDate.of(2026, 12, 9), evening = true, removed = false)),
            of("set_plan", evening)
        )
        assertEquals(
            listOf(ChangeSentence.PlanChanged(null, evening = false, removed = true)),
            of("set_plan", DiffLine("plan", "x", null))
        )
    }

    @Test
    fun `a due change names the day in the server zone`() {
        val sentence = of("set_due", DiffLine("due_at", null, "2026-11-27T17:00:00+05:30")).single()
        assertEquals(ChangeSentence.DueChanged(LocalDate.of(2026, 11, 27), first = true), sentence)
    }

    @Test
    fun `a timestamp late in UTC falls on the next day in the server zone`() {
        val sentence = of("snooze", DiffLine("snoozed_until", null, "2026-11-25T23:00:00+00:00")).single()
        assertEquals(ChangeSentence.Snoozed(LocalDate.of(2026, 11, 26)), sentence)
    }

    @Test
    fun `clearing due and snooze reads as removed and woken`() {
        assertEquals(
            listOf(ChangeSentence.DueRemoved(LocalDate.of(2026, 11, 20))),
            of("set_due", DiffLine("due", "2026-11-20", null))
        )
        assertEquals(listOf(ChangeSentence.Woken), of("unsnooze", DiffLine("snoozed_until", "2026-11-20", null)))
    }

    @Test
    fun `a moved due date and a changed priority name what they were before`() {
        val moved = of("set_due", DiffLine("due_at", "2026-12-30T00:00:00Z", "2027-01-10T00:00:00Z")).single()
        assertEquals(ChangeSentence.DueChanged(LocalDate.of(2027, 1, 10), LocalDate.of(2026, 12, 30)), moved)
        assertEquals(
            ChangeSentence.PriorityChanged(Priority.HIGH, Priority.LOW),
            of("set_priority", DiffLine("priority", "low", "high")).single()
        )
    }

    @Test
    fun `an unreadable date keeps the sentence without a day`() {
        assertEquals(
            listOf(ChangeSentence.DueChanged(null, first = true)),
            of("set_due", DiffLine("due_at", null, "soon"))
        )
    }

    @Test
    fun `done false to true is marked done and done_at adds nothing`() {
        assertEquals(
            listOf(ChangeSentence.MarkedDone),
            of("mark_done", DiffLine("done", "false", "true"), DiffLine("done_at", null, "2026-11-25T10:00:00Z"))
        )
        assertEquals(listOf(ChangeSentence.Reopened), of("mark_undone", DiffLine("done", "true", "false")))
    }

    @Test
    fun `body title priority and project read as sentences`() {
        assertEquals(listOf(ChangeSentence.EditedNote), of("set_body", DiffLine("body", "a", "b")))
        assertEquals(
            listOf(ChangeSentence.Renamed("Decide (notes)")),
            of("update_item", DiffLine("title", "x", "Decide ([notes](http://x))"))
        )
        assertEquals(
            listOf(ChangeSentence.PriorityChanged(Priority.HIGH)),
            of("set_priority", DiffLine("priority", null, "high"))
        )
        assertEquals(
            listOf(ChangeSentence.PriorityRemoved(Priority.HIGH)),
            of("set_priority", DiffLine("priority", "high", null))
        )
        assertEquals(listOf(ChangeSentence.MovedToProject), of("set_project", DiffLine("project_id", null, "p1")))
        assertEquals(listOf(ChangeSentence.RemovedFromProject), of("set_project", DiffLine("project_id", "p1", null)))
        assertEquals(listOf(ChangeSentence.MovedUnder), of("set_parent", DiffLine("parent_id", null, "i1")))
        // Taking an item out from under its parent is not "moved under" (same words as the web, A-B10).
        assertEquals(listOf(ChangeSentence.NoLongerUnder), of("set_parent", DiffLine("parent_id", "i1", null)))
        // With no diff the direction is unknown, so it is neither of those (web: "changed the parent").
        assertEquals(listOf(ChangeSentence.ParentChanged), of("set_parent"))
    }

    @Test
    fun `a tick names its line and any other body edit is an edit`() {
        val twin = DiffLine("body", "- [ ] buy milk\n- [ ] buy milk", "- [ ] buy milk\n- [x] buy milk")
        assertEquals(listOf(ChangeSentence.Ticked("buy milk", checked = true)), of("set_body", twin))
        val nested = DiffLine("body", "intro\n  1. [X] **call** Sam", "intro\n  1. [ ] **call** Sam")
        assertEquals(listOf(ChangeSentence.Ticked("call Sam", checked = false)), of("set_body", nested))
        val two = DiffLine("body", "- [ ] a\n- [ ] b", "- [x] a\n- [x] b")
        assertEquals(listOf(ChangeSentence.EditedNote), of("set_body", two))
        assertEquals(listOf(ChangeSentence.EditedNote), of("set_body", DiffLine("body", "- [ ] a", "- [x] a, done")))
    }

    @Test
    fun `tags name what was added and what was removed`() {
        assertEquals(
            listOf(ChangeSentence.Tagged(listOf("backend")), ChangeSentence.Untagged(listOf("old"))),
            of("add_tags", DiffLine("tags", "old, keep", "keep, backend"))
        )
    }

    @Test
    fun `a change without a diff reads from its operation`() {
        assertEquals(listOf(ChangeSentence.WaitsOnAdded), of("add_dependency"))
        assertEquals(listOf(ChangeSentence.Linked), of("link_items"))
        assertEquals(listOf(ChangeSentence.Edited), of("something_new"))
    }

    @Test
    fun `unknown fields read as Edited once`() {
        assertEquals(
            listOf(ChangeSentence.Edited),
            of("update_item", DiffLine("colour", "a", "b"), DiffLine("size", "1", "2"))
        )
    }

    @Test
    fun `the recent list kinds on Today are known`() {
        assertEquals(ChangeSentence.MarkedDone, ChangeSentences.ofOp("completed"))
        assertEquals(ChangeSentence.Created, ChangeSentences.ofOp("created"))
    }

    @Test
    fun `a change only a task can have says the item is a task`() {
        assertEquals(true, ChangeSentences.isTask("mark_done", listOf(DiffLine("done", "false", "true"))))
        assertEquals(true, ChangeSentences.isTask("set_due", listOf(DiffLine("due_at", null, "2026-11-27"))))
        assertEquals(true, ChangeSentences.isTask("add_dependency", emptyList()))
    }

    @Test
    fun `a change to a note-only field or to is_task false says note`() {
        assertEquals(false, ChangeSentences.isTask("update_item", listOf(DiffLine("is_task", "true", "false"))))
    }

    @Test
    fun `a change that says nothing about the kind is not guessed`() {
        assertEquals(null, ChangeSentences.isTask("set_body", listOf(DiffLine("body", "a", "b"))))
        assertEquals(null, ChangeSentences.isTask("add_item", listOf(DiffLine("__created__", null, "x"))))
    }
}
