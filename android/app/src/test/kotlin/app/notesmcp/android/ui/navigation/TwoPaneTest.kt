package app.notesmcp.android.ui.navigation

import androidx.compose.ui.unit.dp
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class TwoPaneTest {
    private val item = DetailRoute.Item("i1")

    @Test
    fun `tasks and notes go side by side when the content is wide`() {
        assertTrue(TwoPane.applies(Destination.TASKS, emptyList(), 900.dp))
        assertTrue(TwoPane.applies(Destination.NOTES, listOf(item), 627.dp))
    }

    @Test
    fun `phones, other screens and deeper pages keep one pane`() {
        assertFalse(TwoPane.applies(Destination.TASKS, listOf(item), 411.dp))
        assertFalse(TwoPane.applies(Destination.TODAY, listOf(item), 900.dp))
        assertFalse(TwoPane.applies(Destination.TASKS, listOf(item, DetailRoute.Project("p")), 900.dp))
        assertFalse(TwoPane.applies(Destination.TASKS, listOf(DetailRoute.Project("p")), 900.dp))
    }
}
