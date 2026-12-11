package app.notesmcp.android.domain.format

import org.junit.Assert.assertEquals
import org.junit.Test

/** The same durations the web's NM.agentSessions.elapsed is tested with. */
class ElapsedTest {
    @Test
    fun `seconds and minutes read like a clock`() {
        assertEquals("0:07", elapsedText(7))
        assertEquals("12:30", elapsedText(750))
    }

    @Test
    fun `an hour or more adds the hours`() {
        assertEquals("1:02:05", elapsedText(3725))
    }

    @Test
    fun `a negative duration from clock skew is zero`() {
        assertEquals("0:00", elapsedText(-4))
    }
}
