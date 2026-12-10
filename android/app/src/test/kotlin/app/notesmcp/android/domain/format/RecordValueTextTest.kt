package app.notesmcp.android.domain.format

import java.time.ZoneId
import java.util.Locale
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RecordValueTextTest {
    private val berlin = ZoneId.of("Europe/Berlin")

    @Test
    fun `a stored instant reads on the server's clock`() {
        assertEquals("Wed 9 Dec 2026, 10:30", RecordValueText.datetime("2026-12-09T09:30:00Z", berlin, Locale.UK))
        assertEquals("2026-12-09 10:30", RecordValueText.datetimeInput("2026-12-09T09:30:00Z", berlin))
        assertEquals("not a time", RecordValueText.datetime("not a time", berlin, Locale.UK))
    }

    @Test
    fun `only the stored form counts as an instant in a row`() {
        assertTrue(RecordValueText.isStoredInstant("2026-12-09T09:30:00Z"))
        assertFalse(RecordValueText.isStoredInstant("2026-12-09"))
        assertFalse(RecordValueText.isStoredInstant("2026-12-09T09:30:00+01:00"))
    }

    @Test
    fun `money uses its currency's usual decimals and an unknown code is spelled out`() {
        assertEquals("€12.50", RecordValueText.money("12.5", "EUR", Locale.UK))
        val yen = RecordValueText.money("1200", "JPY", Locale.UK)
        assertTrue(yen, yen.endsWith("1,200") && '.' !in yen)
        assertEquals("12.50 XYZ", RecordValueText.money("12.50", "XYZ", Locale.UK))
    }

    @Test
    fun `a percent shows exactly its decimals`() {
        assertEquals("25.0%", RecordValueText.percent(0.25, 1, Locale.UK))
        assertEquals("12.35%", RecordValueText.percent(0.12345, null, Locale.UK))
        assertEquals("50%", RecordValueText.percent(0.5, 0, Locale.UK))
    }

    @Test
    fun `a typed percent becomes the stored fraction and back`() {
        assertEquals(0.25, RecordValueText.percentValue("25")!!, 0.0)
        assertEquals(0.125, RecordValueText.percentValue("12,5%")!!, 0.0)
        assertEquals("25", RecordValueText.percentInput(0.25))
        assertEquals("12.5", RecordValueText.percentInput(0.125))
        assertNull(RecordValueText.percentValue("lots"))
    }
}
