package app.notesmcp.android.ui.feature.item

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class RepeatChoiceTest {
    @Test
    fun `the choices are the web's, sent as the server's stored keys`() {
        assertEquals(
            listOf("days:1", "weekdays:1", "weeks:1", "weeks:2", "months:1", "years:1", null),
            RepeatChoice.entries.map { it.rule }
        )
    }

    @Test
    fun `there is a way to stop repeating and no two choices share a phrase`() {
        assertTrue(RepeatChoice.entries.any { it.rule == null })
        assertEquals(RepeatChoice.entries.size, RepeatChoice.entries.map { it.rule }.toSet().size)
    }
}
