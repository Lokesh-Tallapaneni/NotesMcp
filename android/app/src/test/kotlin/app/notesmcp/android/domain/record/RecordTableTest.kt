package app.notesmcp.android.domain.record

import app.notesmcp.android.domain.model.RecordFieldDef
import app.notesmcp.android.domain.model.RecordFieldKind
import app.notesmcp.android.domain.model.RecordTypeDefinition
import java.time.ZoneId
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RecordTableTest {
    private val berlin = ZoneId.of("Europe/Berlin")

    @Test
    fun `a query survives its saved form, a value with colons included`() {
        val query = RecordTableQuery(
            RecordSort("amount", descending = true),
            listOf(RecordFilter("stage", "eq", "Won: big"), RecordFilter("amount", "gt", "10000"))
        )
        assertEquals(query, RecordTableQuery.decode(query.encode()))
        val searched = query.copy(text = "acme: renewal")
        assertEquals(searched, RecordTableQuery.decode(searched.encode()))
        assertTrue(!RecordTableQuery(text = "x").isDefault)
    }

    @Test
    fun `the default query saves as nothing and reads back as the default`() {
        assertEquals("", RecordTableQuery().encode())
        assertTrue(RecordTableQuery.decode("").isDefault)
    }

    @Test
    fun `what the type no longer offers is dropped`() {
        val definition = RecordTypeDefinition(
            "Deal",
            listOf(RecordFieldDef("stage", RecordFieldKind.TEXT)),
            listOf("stage"),
            filterable = mapOf("stage" to listOf("contains", "eq", "ne")),
            sortable = listOf("stage")
        )
        val query = RecordTableQuery(
            RecordSort("gone"),
            listOf(
                RecordFilter("gone", "eq", "x"),
                RecordFilter("stage", "lt", "x"),
                RecordFilter("stage", "eq", "new")
            )
        )
        assertEquals(
            RecordTableQuery(null, listOf(RecordFilter("stage", "eq", "new"))),
            query.keepOffered(definition)
        )
    }

    @Test
    fun `each kind sends the value it compares`() {
        fun of(kind: RecordFieldKind, text: String, options: List<String> = emptyList()) =
            RecordFilterValue.of(RecordFieldDef("f", kind, options = options), text, berlin)
        assertEquals(12.5, of(RecordFieldKind.NUMBER, "12,5"))
        assertEquals(0.25, of(RecordFieldKind.PERCENT, "25"))
        assertEquals(10000.0, of(RecordFieldKind.MONEY, "10000"))
        assertEquals(true, of(RecordFieldKind.BOOLEAN, "true"))
        assertEquals("2026-12-09", of(RecordFieldKind.DATE, "2026-12-09"))
        assertEquals("Won", of(RecordFieldKind.ENUM, "Won", listOf("Won", "Lost")))
        assertEquals("acme", of(RecordFieldKind.TEXT, " acme "))
    }

    @Test
    fun `a date and time is read on the server's clock and sent in UTC`() {
        val field = RecordFieldDef("closes", RecordFieldKind.DATETIME)
        assertEquals("2026-12-09T08:30:00Z", RecordFilterValue.of(field, "2026-12-09 09:30", berlin))
        assertEquals("2026-12-08T23:00:00Z", RecordFilterValue.of(field, "2026-12-09", berlin))
    }

    @Test
    fun `a value its field can never hold keeps Apply off`() {
        fun of(kind: RecordFieldKind, text: String) = RecordFilterValue.of(RecordFieldDef("f", kind), text, berlin)
        assertNull(of(RecordFieldKind.NUMBER, "lots"))
        assertNull(of(RecordFieldKind.DATE, "12/09/2026"))
        assertNull(of(RecordFieldKind.DATETIME, "fri 3pm"))
        assertNull(of(RecordFieldKind.ENUM, "Maybe"))
        assertNull(of(RecordFieldKind.TEXT, "   "))
    }
}
