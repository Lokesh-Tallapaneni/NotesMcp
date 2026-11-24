package app.notesmcp.android.core.time

import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Test

class ServerTimeClockTest {
    private var phoneNow = Instant.parse("2026-11-24T10:00:00Z")
    private val clock = ServerTimeClock { phoneNow }

    @Test
    fun `before any answer it is the phone's clock`() {
        assertEquals(phoneNow, clock.now())
    }

    @Test
    fun `after an answer it runs on the server's time even when the phone clock is wrong`() {
        clock.heard(Instant.parse("2026-11-24T12:00:00Z"))
        phoneNow = phoneNow.plusSeconds(60)
        assertEquals(Instant.parse("2026-11-24T12:01:00Z"), clock.now())
    }

    @Test
    fun `a later answer replaces the earlier difference`() {
        clock.heard(Instant.parse("2026-11-24T12:00:00Z"))
        clock.heard(phoneNow)
        assertEquals(phoneNow, clock.now())
    }
}
