package app.notesmcp.android.ui.feature.item

import app.notesmcp.android.domain.model.ItemDetail
import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PlanChoiceTest {
    private val stamp = "2026-12-19T09:00:00+00:00"
    private val today = LocalDate.parse("2026-12-19")

    private fun detail(day: String?, evening: Boolean = false) = ItemDetail(
        id = "item1", title = "Title", body = "", bodyTruncated = false, isTask = true, done = false,
        status = null, daysOverdue = 0, priority = null, dueAt = null, snoozedUntil = null, projectId = null,
        projectName = null, tags = emptyList(), source = "local", externalUrl = "", createdAt = stamp,
        updatedAt = stamp, archived = false, placeholder = false, lastChange = null, children = emptyList(),
        waitsOn = emptyList(), holdsUp = emptyList(), progress = null, links = emptyList(), backlinks = emptyList(),
        planDay = day, planEvening = evening
    )

    @Test
    fun `the plan sheet marks today, this evening or tomorrow as set`() {
        assertEquals(PlanChoice.TODAY, PlanChoice.of(detail("2026-12-19"), today))
        assertEquals(PlanChoice.EVENING, PlanChoice.of(detail("2026-12-19", evening = true), today))
        assertEquals(PlanChoice.TOMORROW, PlanChoice.of(detail("2026-12-20"), today))
    }

    @Test
    fun `no plan, a plan for another day or an unreadable day marks nothing`() {
        assertNull(PlanChoice.of(detail(null), today))
        assertNull(PlanChoice.of(detail("2026-12-24"), today))
        assertNull(PlanChoice.of(detail("2026-12-18"), today))
        assertNull(PlanChoice.of(detail("not a day"), today))
    }
}
