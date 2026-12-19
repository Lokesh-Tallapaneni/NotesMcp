package app.notesmcp.android.ui.designsystem.components

import androidx.compose.ui.unit.dp
import org.junit.Assert.assertEquals
import org.junit.Test

/** Several toast hosts share one clearance; a host showing nothing must never drop the room under another's toast. */
class ToastClearanceTest {
    private val quickAdd = Any()
    private val tasks = Any()

    @Test
    fun `an empty host measuring after a shown toast keeps the toast's room`() {
        val clearance = ToastClearance()
        clearance.report(quickAdd, 64.dp)
        clearance.report(tasks, 0.dp)
        assertEquals(64.dp, clearance.height)
    }

    @Test
    fun `the room goes when the last toast closes`() {
        val clearance = ToastClearance()
        clearance.report(quickAdd, 64.dp)
        clearance.report(tasks, 72.dp)
        assertEquals(72.dp, clearance.height)
        clearance.report(tasks, 0.dp)
        assertEquals(64.dp, clearance.height)
        clearance.report(quickAdd, 0.dp)
        assertEquals(0.dp, clearance.height)
    }
}
