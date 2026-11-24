package app.notesmcp.android.ui.common

import org.junit.Assert.assertEquals
import org.junit.Test

class WindowSizeTest {
    @Test
    fun `phone widths are compact`() {
        assertEquals(WindowSize.COMPACT, WindowSize.fromWidthDp(360))
        assertEquals(WindowSize.COMPACT, WindowSize.fromWidthDp(599))
    }

    @Test
    fun `600 to 839 is medium`() {
        assertEquals(WindowSize.MEDIUM, WindowSize.fromWidthDp(600))
        assertEquals(WindowSize.MEDIUM, WindowSize.fromWidthDp(839))
    }

    @Test
    fun `840 and wider is expanded`() {
        assertEquals(WindowSize.EXPANDED, WindowSize.fromWidthDp(840))
        assertEquals(WindowSize.EXPANDED, WindowSize.fromWidthDp(1280))
    }
}
