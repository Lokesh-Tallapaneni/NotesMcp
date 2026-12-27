package app.notesmcp.android.ui.navigation

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AddButtonTest {
    @Test
    fun `the plus button on Notes adds a note and elsewhere leaves the kind open`() {
        assertEquals(false, Destination.addsAsTask(Destination.NOTES))
        listOf(Destination.TODAY, Destination.INBOX, Destination.TASKS, Destination.UPCOMING)
            .forEach { assertEquals(it.name, null, Destination.addsAsTask(it)) }
    }

    @Test
    fun `lists where adding is natural keep the plus button`() {
        listOf(Destination.TODAY, Destination.INBOX, Destination.TASKS, Destination.NOTES, Destination.UPCOMING)
            .forEach { assertTrue(it.name, Destination.showsAddButton(it, null)) }
    }

    @Test
    fun `screens that are not about adding hide it`() {
        listOf(
            Destination.REVIEW,
            Destination.SEARCH,
            Destination.MAP,
            Destination.INSIGHTS,
            Destination.SOURCES,
            Destination.SETTINGS,
            Destination.AGENTS,
            Destination.ACTIVITY,
            Destination.ARCHIVE
        ).forEach { assertFalse(it.name, Destination.showsAddButton(it, null)) }
    }

    @Test
    fun `projects and tags have their own New button so the plus that adds a task is not drawn there`() {
        listOf(Destination.PROJECTS, Destination.TAGS)
            .forEach { assertFalse(it.name, Destination.showsAddButton(it, null)) }
    }

    @Test
    fun `an item page hides it whatever is underneath`() {
        assertFalse(Destination.showsAddButton(Destination.TODAY, DetailRoute.Item("a")))
        assertFalse(Destination.showsAddButton(Destination.AGENTS, DetailRoute.AgentRun("r")))
        assertFalse(Destination.showsAddButton(Destination.AGENTS, DetailRoute.Automation("a")))
    }

    @Test
    fun `a project page keeps it even over a screen that hides it`() {
        assertTrue(Destination.showsAddButton(Destination.SETTINGS, DetailRoute.Project("p")))
    }

    @Test
    fun `a map cluster survives being written down, the no-project one included`() {
        val cluster = DetailRoute.MapCluster("p1", "Eng › Payments")
        assertEquals(cluster, DetailRoute.decode(cluster.encode()))
        val none = DetailRoute.MapCluster(null, "No project")
        assertEquals(none, DetailRoute.decode(none.encode()))
    }

    @Test
    fun `add_button_hidden_on_chat_screens`() {
        assertFalse(Destination.showsAddButton(Destination.AGENTS, null))
        assertFalse(Destination.showsAddButton(Destination.TODAY, DetailRoute.AgentChat("group:01JF")))
    }

    @Test
    fun `a chat survives being written down`() {
        val chat = DetailRoute.AgentChat("pair:Kp3Lr7Qa:Bd9Xy2Wq")
        assertEquals(chat, DetailRoute.decode(chat.encode()))
    }

    @Test
    fun `a chat opened at a found post keeps the post`() {
        val chat = DetailRoute.AgentChat("pair:Kp3Lr7Qa:Bd9Xy2Wq", "01JF1MSG000000000000000005")
        assertEquals(chat, DetailRoute.decode(chat.encode()))
    }

    @Test
    fun `on a project page it adds a task to that project`() {
        assertEquals("p", Destination.addsToProject(DetailRoute.Project("p")))
        assertEquals(null, Destination.addsToProject(null))
        assertEquals(null, Destination.addsToProject(DetailRoute.Item("a")))
    }

    @Test
    fun `a record type's list keeps it, since adding a record is its main action`() {
        assertTrue(Destination.showsAddButton(Destination.RECORDS, DetailRoute.RecordType("p", "job")))
    }
}
