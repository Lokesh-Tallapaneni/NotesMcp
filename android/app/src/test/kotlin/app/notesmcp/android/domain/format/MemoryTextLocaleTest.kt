package app.notesmcp.android.domain.format

import java.util.Locale
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Test

/** Memory is written with the phone's own decimal mark ("1,5 GB" on a German phone). */
class MemoryTextLocaleTest {
    private val before = Locale.getDefault()

    @After
    fun restore() {
        Locale.setDefault(before)
    }

    @Test
    fun `gigabytes use the phone's decimal mark`() {
        Locale.setDefault(Locale.GERMANY)
        assertEquals("1,5 GB", memoryText(1536L * 1024 * 1024))
    }

    @Test
    fun `an English phone keeps the point`() {
        Locale.setDefault(Locale.UK)
        assertEquals("1.5 GB", memoryText(1536L * 1024 * 1024))
    }
}
