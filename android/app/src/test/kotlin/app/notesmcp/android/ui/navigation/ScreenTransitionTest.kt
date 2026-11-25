package app.notesmcp.android.ui.navigation

import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.ui.common.buzzes
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ScreenTransitionTest {
    @Test
    fun `opening a screen moves forward and going back moves back`() {
        assertEquals(NavDirection.FORWARD, navDirection(0, 1))
        assertEquals(NavDirection.FORWARD, navDirection(1, 2))
        assertEquals(NavDirection.BACK, navDirection(2, 1))
        assertEquals(NavDirection.BACK, navDirection(1, 0))
    }

    @Test
    fun `the same depth does not slide`() {
        assertEquals(NavDirection.NONE, navDirection(1, 1))
    }

    @Test
    fun `back progress is clamped to the range the animation understands`() {
        assertEquals(0f, backProgress(-0.2f), 0f)
        assertEquals(0.4f, backProgress(0.4f), 0f)
        assertEquals(1f, backProgress(1.7f), 0f)
    }

    @Test
    fun `only completing buzzes`() {
        assertTrue(ItemAction.Complete().buzzes())
        assertFalse(ItemAction.Reopen.buzzes())
        assertFalse(ItemAction.Archive.buzzes())
        assertFalse(ItemAction.Snooze("2026-11-20T09:00:00+00:00").buzzes())
    }
}
