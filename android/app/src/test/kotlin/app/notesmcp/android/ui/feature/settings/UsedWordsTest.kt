package app.notesmcp.android.ui.feature.settings

import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Test

class UsedWordsTest {
    private val now = Instant.parse("2026-12-19T12:00:00Z")

    @Test
    fun `a key says how many days ago it was last used, or that it never was`() {
        assertEquals(UsedWords.Never, usedWords(null, now))
        assertEquals(UsedWords.Never, usedWords("not a time", now))
        assertEquals(UsedWords.DaysAgo(0), usedWords("2026-12-19T08:00:00+00:00", now))
        assertEquals(UsedWords.DaysAgo(3), usedWords("2026-12-16T11:00:00+00:00", now))
    }
}
