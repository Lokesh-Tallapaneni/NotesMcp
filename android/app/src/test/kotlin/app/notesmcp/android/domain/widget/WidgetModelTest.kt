package app.notesmcp.android.domain.widget

import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.model.TodayContent
import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WidgetModelTest {
    private fun task(n: Int) = TaskSummary(
        id = "t$n",
        title = "Task $n",
        status = TaskStatus.OPEN,
        done = false,
        projectName = null,
        dueAt = null,
        daysOverdue = 0,
        waitingOn = 0,
        holdsUp = 0,
        priority = null,
        tags = emptyList(),
        source = "local",
        pending = false
    )

    private fun today(count: Int) = TodayContent(
        date = LocalDate.of(2026, 11, 25),
        actNow = (1..count).map(::task),
        holdingUp = emptyList(),
        restOfWeek = emptyList(),
        backFromSnooze = emptyList()
    )

    @Test
    fun `the first few titles are shown with the full count`() {
        val state = widgetState(today(6), locked = false)
        assertEquals(6, state.count)
        assertEquals(listOf("Task 1", "Task 2", "Task 3", "Task 4"), state.titles)
        assertFalse(state.hidden)
    }

    @Test
    fun `with the app lock on only the count is shown`() {
        val state = widgetState(today(3), locked = true)
        assertEquals(3, state.count)
        assertTrue(state.titles.isEmpty() && state.hidden)
    }

    @Test
    fun `nothing due, or no data yet, is an empty widget and never hidden`() {
        assertEquals(WidgetState(0, emptyList(), false), widgetState(today(0), locked = true))
        assertEquals(WidgetState(0, emptyList(), false), widgetState(null, locked = false))
    }

    @Test
    fun `the count includes overdue tasks the server left out of the list`() {
        assertEquals(46, widgetState(today(6).copy(actNowHidden = 40), locked = false).count)
    }

    @Test
    fun `tasks past the titles shown are counted as more`() {
        assertEquals(2, widgetState(today(6), locked = false).more)
        assertEquals(0, widgetState(today(3), locked = false).more)
        assertEquals(0, widgetState(today(6), locked = true).more)
    }

    @Test
    fun `signed out is said, never shown as nothing due`() {
        val state = widgetState(today(6), locked = false, signedIn = false)
        assertTrue(state.signedOut)
        assertEquals(0, state.count)
        assertTrue(state.titles.isEmpty())
    }

    @Test
    fun `a taller widget lists more titles and keeps a line for the rest`() {
        // Each line 18 dp under 72 dp of header and padding: 224 dp holds 8 lines.
        assertEquals(7, titlesThatFit(224f, chromeDp = 72f, lineDp = 18f, count = 9))
        assertEquals(8, titlesThatFit(224f, chromeDp = 72f, lineDp = 18f, count = 8))
        assertEquals(3, titlesThatFit(224f, chromeDp = 72f, lineDp = 18f, count = 3))
    }

    @Test
    fun `the smallest widget still lists one title`() {
        assertEquals(1, titlesThatFit(90f, chromeDp = 72f, lineDp = 18f, count = 5))
    }
}
