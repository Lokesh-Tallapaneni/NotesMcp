package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.Usage
import java.util.Locale
import org.junit.Assert.assertEquals
import org.junit.Test

/** The same numbers as the web's NM.agentChatWords.usageText. */
class UsageTextTest {
    @Test
    fun memoryUnderOneGigabyteIsWholeMegabytesAndNeverZero() {
        assertEquals("210 MB", memoryText(210L * 1024 * 1024))
        assertEquals("1 MB", memoryText(1000))
    }

    @Test
    fun memoryFromOneGigabyteHasOneDecimal() {
        // English here: the default is the phone's own locale (MemoryTextLocaleTest covers that).
        assertEquals("1.5 GB", memoryText(1536L * 1024 * 1024, Locale.ENGLISH))
    }

    @Test
    fun cpuIsAWholePercentAndMayPassAHundred() {
        assertEquals(12, cpuPercent(Usage(12.4, 0)))
        assertEquals(181, cpuPercent(Usage(180.6, 0)))
    }
}
