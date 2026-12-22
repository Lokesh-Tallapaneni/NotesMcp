package app.notesmcp.android.ui.navigation

import androidx.compose.ui.unit.dp
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TwoPaneTest {
    private val item = DetailRoute.Item("i1")
    private val type = DetailRoute.RecordType("p1", "Job")

    @Test
    fun `tasks and notes go side by side from two phone widths of content`() {
        assertTrue(TwoPane.applies(Destination.TASKS, emptyList(), 900.dp))
        // A 10-inch tablet in portrait (800 dp) beside the 80 dp rail.
        assertTrue(TwoPane.applies(Destination.NOTES, listOf(item), 720.dp))
    }

    @Test
    fun `under 720 dp of content one pane is kept, so the list is never a sliver`() {
        assertFalse(TwoPane.applies(Destination.NOTES, listOf(item), 627.dp))
        assertFalse(TwoPane.applies(Destination.TASKS, emptyList(), 719.dp))
    }

    @Test
    fun `today, inbox, upcoming and search show the open item beside the list`() {
        listOf(Destination.TODAY, Destination.INBOX, Destination.UPCOMING, Destination.SEARCH).forEach {
            assertEquals(PaneSplit(null, item), TwoPane.split(it, listOf(item), 900.dp))
            assertEquals(PaneSplit(null, null), TwoPane.split(it, emptyList(), 900.dp))
        }
    }

    @Test
    fun `projects show the open project beside the list`() {
        val project = DetailRoute.Project("p1")
        assertEquals(PaneSplit(null, project), TwoPane.split(Destination.PROJECTS, listOf(project), 900.dp))
        assertNull(TwoPane.split(Destination.PROJECTS, listOf(item), 900.dp))
    }

    @Test
    fun `records show a type beside the overview, then a record or the form beside the type`() {
        val record = DetailRoute.Record("r1")
        val form = DetailRoute.RecordForm("p1", "Job", "r1")
        assertEquals(PaneSplit(null, type), TwoPane.split(Destination.RECORDS, listOf(type), 900.dp))
        assertEquals(PaneSplit(type, record), TwoPane.split(Destination.RECORDS, listOf(type, record), 900.dp))
        assertEquals(PaneSplit(type, form), TwoPane.split(Destination.RECORDS, listOf(type, form), 900.dp))
        assertEquals(PaneSplit(type, form), TwoPane.split(Destination.RECORDS, listOf(type, record, form), 900.dp))
        assertNull(TwoPane.split(Destination.RECORDS, listOf(type, record, DetailRoute.Item("i1")), 900.dp))
        assertNull(TwoPane.split(Destination.TASKS, listOf(type, record), 900.dp))
    }

    @Test
    fun `the open page's id marks its row in the list`() {
        assertEquals("i1", PaneSplit(null, item).openId)
        assertEquals("r1", PaneSplit(type, DetailRoute.Record("r1")).openId)
        assertEquals("p1/Job", PaneSplit(null, type).openId)
        assertNull(PaneSplit(type, DetailRoute.RecordForm("p1", "Job", null)).openId)
    }

    @Test
    fun `phones, other screens and deeper pages keep one pane`() {
        assertFalse(TwoPane.applies(Destination.TASKS, listOf(item), 411.dp))
        assertFalse(TwoPane.applies(Destination.SETTINGS, listOf(item), 900.dp))
        assertFalse(TwoPane.applies(Destination.TASKS, listOf(item, DetailRoute.Project("p")), 900.dp))
        assertFalse(TwoPane.applies(Destination.TASKS, listOf(DetailRoute.Project("p")), 900.dp))
    }
}
