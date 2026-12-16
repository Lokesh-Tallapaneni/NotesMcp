package app.notesmcp.android.ui.feature.records

import app.notesmcp.android.R
import org.junit.Assert.assertEquals
import org.junit.Test

/** A record or record type row shows the records icon, so it never reads as a note. */
class RecordRowContentTest {
    @Test
    fun `a record row shows the records icon and keeps its values and broken-rule count`() {
        val row = recordRowContent("Acme Roofing", listOf("Sam"), due = "2 broken rules")
        assertEquals(R.drawable.ic_records, row.iconRes)
        assertEquals("Acme Roofing", row.title)
        assertEquals(listOf("Sam"), row.meta)
        assertEquals("2 broken rules", row.due)
    }
}
