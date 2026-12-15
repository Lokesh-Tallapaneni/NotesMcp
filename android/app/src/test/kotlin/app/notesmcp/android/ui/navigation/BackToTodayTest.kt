package app.notesmcp.android.ui.navigation

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** With no page open, Back on a top-level screen goes to Today; only Back on Today leaves the app. */
class BackToTodayTest {
    @Test
    fun `every top-level screen but Today steps back to Today`() {
        Destination.entries.filter { it != Destination.TODAY }.forEach {
            assertEquals(it.name, Destination.TODAY, Destination.backFrom(it))
        }
    }

    @Test
    fun `Back on Today is left to the system, which closes the app`() {
        assertNull(Destination.backFrom(Destination.TODAY))
    }
}
