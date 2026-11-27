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

    @Test
    fun `a phone on its side keeps the rail instead of the sidebar`() {
        assertEquals(WindowSize.MEDIUM, WindowSize.of(widthDp = 880, heightDp = 406))
        assertEquals(WindowSize.MEDIUM, WindowSize.of(widthDp = 840, heightDp = 479))
    }

    @Test
    fun `a tall wide window still gets the sidebar and narrow ones are unchanged`() {
        assertEquals(WindowSize.EXPANDED, WindowSize.of(widthDp = 840, heightDp = 480))
        assertEquals(WindowSize.COMPACT, WindowSize.of(widthDp = 400, heightDp = 300))
        assertEquals(WindowSize.MEDIUM, WindowSize.of(widthDp = 700, heightDp = 300))
    }
}
