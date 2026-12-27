package app.notesmcp.android.ui.navigation

import app.notesmcp.android.domain.link.DeepLink
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RoutesTest {
    private val every: List<DetailRoute> = listOf(
        DetailRoute.Item("i1"),
        DetailRoute.Project("p1"),
        DetailRoute.Record("r1"),
        DetailRoute.RecordType("p1", "Job|Board"),
        DetailRoute.RecordForm("p1", "Job", null),
        DetailRoute.RecordForm("p1", "Job", "r2"),
        DetailRoute.AgentRun("run1"),
        DetailRoute.Automation("auto1"),
        DetailRoute.Queue,
        DetailRoute.AgentAdmin,
        DetailRoute.MapCluster(null, "No project"),
        DetailRoute.MapCluster("p1", "Data › API"),
        DetailRoute.Attachment("a1", "report|final.pdf", "application/pdf", 1234)
    )

    @Test
    fun `every page reads back as itself after the process is recreated`() {
        assertEquals(every, BackStack.decode(BackStack.encode(every)))
    }

    @Test
    fun `an empty or unreadable stack is no pages`() {
        assertEquals(emptyList<DetailRoute>(), BackStack.decode(""))
        assertEquals(listOf(DetailRoute.Item("i1")), BackStack.decode("nonsense\nitem:i1"))
    }

    @Test
    fun `opening a page stacks it on top`() {
        val stack = listOf(DetailRoute.Project("p1"))
        assertEquals(stack + DetailRoute.Item("i1"), BackStack.push(stack, DetailRoute.Item("i1"), twoPane = false))
    }

    @Test
    fun `the chat of a run that started takes the run's place, so Back leaves both`() {
        val stack = listOf(DetailRoute.Automation("a"), DetailRoute.AgentRun("r"))
        val chat = DetailRoute.AgentChat("c")
        assertEquals(listOf(DetailRoute.Automation("a"), chat), BackStack.push(stack, chat, twoPane = false))
    }

    @Test
    fun `beside the list another item replaces the open one`() {
        val stack = listOf(DetailRoute.Item("i1"))
        assertEquals(listOf(DetailRoute.Item("i2")), BackStack.push(stack, DetailRoute.Item("i2"), twoPane = true))
    }

    @Test
    fun `beside the list a page that is not an item still stacks`() {
        val stack = listOf(DetailRoute.Item("i1"))
        val pushed = BackStack.push(stack, DetailRoute.Project("p1"), twoPane = true)
        assertEquals(stack + DetailRoute.Project("p1"), pushed)
    }

    @Test
    fun `a page opened from the list pane replaces whatever was open beside it`() {
        val type = DetailRoute.RecordType("p1", "Job")
        val stack = listOf(type, DetailRoute.Record("r1"))
        assertEquals(listOf(type, DetailRoute.Record("r2")), BackStack.openBeside(stack, 1, DetailRoute.Record("r2")))
        assertEquals(listOf(DetailRoute.Project("p2")), BackStack.openBeside(stack, 0, DetailRoute.Project("p2")))
    }

    @Test
    fun `back drops only the top page, and nothing when none is open`() {
        assertEquals(listOf(DetailRoute.Item("i1")), BackStack.pop(listOf(DetailRoute.Item("i1"), DetailRoute.Queue)))
        assertEquals(emptyList<DetailRoute>(), BackStack.pop(emptyList()))
    }

    @Test
    fun `every screen a link may open has a destination`() {
        DeepLink.SCREENS.forEach { screen ->
            assertEquals(screen, destinationNamed(screen).name.lowercase())
        }
    }

    @Test
    fun `an unknown screen name opens Today`() {
        assertEquals(Destination.TODAY, destinationNamed("nowhere"))
        assertEquals(Destination.UPCOMING, destinationNamed("UpComing"))
    }

    @Test
    fun `a jump names a screen by its web path`() {
        assertEquals(Destination.UPCOMING, destinationAt("/upcoming"))
        assertEquals(Destination.INSIGHTS, destinationAt("/insights"))
        assertNull(destinationAt("/nowhere"))
        assertNull(destinationAt("upcoming"))
    }

    @Test
    fun `a row opened from a list, a record type or the list beside an item names the list to step through`() {
        assertTrue(BackStack.opensFromList(emptyList(), DetailRoute.Item("i1"), twoPane = false))
        assertTrue(
            BackStack.opensFromList(listOf(DetailRoute.RecordType("p1", "Deal")), DetailRoute.Record("r1"), false)
        )
        assertTrue(BackStack.opensFromList(listOf(DetailRoute.Item("i1")), DetailRoute.Item("i2"), twoPane = true))
        assertFalse(BackStack.opensFromList(listOf(DetailRoute.Item("i1")), DetailRoute.Item("i2"), twoPane = false))
        assertFalse(BackStack.opensFromList(listOf(DetailRoute.Record("r1")), DetailRoute.Record("r2"), false))
    }

    @Test
    fun `a step replaces the open item or record and leaves the pages under it`() {
        val records = listOf(DetailRoute.RecordType("p1", "Deal"), DetailRoute.Record("r1"))
        assertEquals(
            listOf(DetailRoute.RecordType("p1", "Deal"), DetailRoute.Record("r2")),
            BackStack.step(records, "r2")
        )
        assertEquals(listOf(DetailRoute.Item("i2")), BackStack.step(listOf(DetailRoute.Item("i1")), "i2"))
        assertNull(BackStack.step(listOf(DetailRoute.Project("p1")), "i2"))
        assertNull(BackStack.step(emptyList(), "i2"))
    }
}
