package app.notesmcp.android.domain.task

import org.junit.Assert.assertEquals
import org.junit.Test

class SavedViewsTest {
    @Test
    fun `a view from the web maps every choice`() {
        val state = mapOf("tab" to "overdue", "group" to "project", "order" to "priority", "q" to "#backend")
        assertEquals(
            TaskQuery(TaskTab.OVERDUE, "#backend", false, TaskGroup.PROJECT, TaskOrder.PRIORITY),
            SavedViews.queryOf(state)
        )
    }

    @Test
    fun `show done and the today and no due tabs are read`() {
        assertEquals(true, SavedViews.queryOf(mapOf("showDone" to "true")).showDone)
        assertEquals(TaskTab.DUE_TODAY, SavedViews.queryOf(mapOf("tab" to "today")).tab)
        assertEquals(TaskTab.NO_DUE, SavedViews.queryOf(mapOf("tab" to "nodue")).tab)
    }

    @Test
    fun `unknown or missing values fall back to the defaults`() {
        assertEquals(TaskQuery(), SavedViews.queryOf(emptyMap()))
        val odd = mapOf("tab" to "someday", "group" to "mood", "order" to "random")
        assertEquals(TaskQuery(), SavedViews.queryOf(odd))
    }

    @Test
    fun `saving stores only what differs from the defaults and the tab`() {
        assertEquals(mapOf("tab" to "all"), SavedViews.stateOf(TaskQuery()))
        val query = TaskQuery(TaskTab.WAITING, " #ops ", true, TaskGroup.DUE, TaskOrder.TITLE)
        assertEquals(
            mapOf("tab" to "waiting", "q" to "#ops", "showDone" to "true", "group" to "due", "order" to "title"),
            SavedViews.stateOf(query)
        )
    }

    @Test
    fun `a saved query round trips`() {
        val query = TaskQuery(TaskTab.NO_DUE, "call", false, TaskGroup.STATUS, TaskOrder.DUE)
        assertEquals(query, SavedViews.queryOf(SavedViews.stateOf(query)))
    }
}
