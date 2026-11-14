package app.notesmcp.android.domain.freshness

import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FreshnessTest {
    private val now = Instant.parse("2026-11-15T12:00:00Z")

    private fun ago(seconds: Long) = Freshness.of(now.minusSeconds(seconds), now)

    @Test
    fun `never when there is no time`() {
        assertEquals(Freshness.Never, Freshness.of(null, now))
    }

    @Test
    fun `under a minute is just now`() {
        assertEquals(Freshness.JustNow, ago(0))
        assertEquals(Freshness.JustNow, ago(59))
    }

    @Test
    fun `minutes then hours then days`() {
        assertEquals(Freshness.MinutesAgo(1), ago(60))
        assertEquals(Freshness.MinutesAgo(59), ago(59 * 60 + 59))
        assertEquals(Freshness.HoursAgo(1), ago(3600))
        assertEquals(Freshness.HoursAgo(23), ago(23 * 3600 + 3599))
        assertEquals(Freshness.DaysAgo(1), ago(24 * 3600))
        assertEquals(Freshness.DaysAgo(10), ago(10 * 24 * 3600))
    }

    @Test
    fun `a time in the future counts as just now`() {
        assertEquals(Freshness.JustNow, Freshness.of(now.plusSeconds(30), now))
    }

    @Test
    fun `only a day or more is stale`() {
        assertFalse(ago(23 * 3600).isStale)
        assertTrue(ago(24 * 3600).isStale)
        assertFalse(Freshness.Never.isStale)
    }
}
