package app.notesmcp.android.ui.feature.item

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class RepeatChoiceTest {
    @Test
    fun `each choice sends a phrase the server reads`() {
        assertEquals(
            listOf("daily", "every weekday", "weekly", "monthly", null),
            RepeatChoice.entries.map { it.rule }
        )
    }

    @Test
    fun `there is a way to stop repeating and no two choices share a phrase`() {
        assertTrue(RepeatChoice.entries.any { it.rule == null })
        assertEquals(RepeatChoice.entries.size, RepeatChoice.entries.map { it.rule }.toSet().size)
    }
}
