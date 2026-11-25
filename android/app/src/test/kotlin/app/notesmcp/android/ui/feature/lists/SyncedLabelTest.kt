package app.notesmcp.android.ui.feature.lists

import app.notesmcp.android.R
import org.junit.Assert.assertEquals
import org.junit.Test

class SyncedLabelTest {
    @Test
    fun anUnknownAgeSaysOnlySynced() {
        assertEquals(R.string.sources_synced to null, syncedLabel(null))
    }

    @Test
    fun underAMinuteSaysJustNow() {
        assertEquals(R.string.sources_synced_now to null, syncedLabel(59))
    }

    @Test
    fun minutesCountWholeMinutes() {
        assertEquals(R.string.sources_synced_minutes to 3, syncedLabel(200))
    }

    @Test
    fun anHourOrMoreCountsHours() {
        assertEquals(R.string.sources_synced_hours to 5, syncedLabel(5 * 3600L + 59))
    }

    @Test
    fun aDayOrMoreCountsDays() {
        assertEquals(R.string.sources_synced_days to 2, syncedLabel(2 * 86_400L + 3600))
    }
}
