package app.notesmcp.android.ui.designsystem.components

import org.junit.Assert.assertEquals
import org.junit.Test

class StackedColumnsTest {
    @Test
    fun `the axis ends on an even number so its half is whole`() {
        assertEquals(listOf(2, 2, 2, 4, 8), listOf(0, 1, 2, 3, 7).map(::axisTop))
    }
}
