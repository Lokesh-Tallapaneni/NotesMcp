package app.notesmcp.android.domain.record

import app.notesmcp.android.domain.model.RecordFieldDef
import app.notesmcp.android.domain.model.RecordFieldKind
import app.notesmcp.android.domain.model.RecordTypeDefinition
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class RecordBoardTest {
    private val stage = RecordFieldDef("stage", RecordFieldKind.ENUM, options = listOf("Lead", "Won"))
    private val size = RecordFieldDef("size", RecordFieldKind.ENUM, required = true, options = listOf("S", "L"))
    private val deal = RecordTypeDefinition(
        "Deal",
        listOf(RecordFieldDef("title", RecordFieldKind.TEXT), stage, size),
        shownFields = listOf("title", "stage")
    )

    @Test
    fun `an optional field gets a No value column and a required one does not`() {
        assertEquals(listOf("Lead", "Won", ""), RecordBoard.keys(stage))
        assertEquals(listOf("S", "L"), RecordBoard.keys(size))
    }

    @Test
    fun `the asked field is used while the type still has it, else the first enum`() {
        assertEquals("size", RecordBoard.fieldFor(deal, "size")?.name)
        assertEquals("stage", RecordBoard.fieldFor(deal, "gone")?.name)
        assertNull(RecordBoard.fieldFor(deal.copy(fields = deal.fields.take(1)), null))
    }

    @Test
    fun `a column reads its value, or the empty field, with each row's version`() {
        assertEquals(Triple("stage", "eq", "Won"), RecordBoard.filter("stage", "Won"))
        assertEquals("is_empty", RecordBoard.filter("stage", "").second)
        assertEquals(listOf("title", "stage", "size", "updated_at"), RecordBoard.fields(deal, "size"))
        assertNull(RecordBoard.valueOf(""))
    }

    @Test
    fun `a moved card leads its new column and both counts follow`() {
        val card = RecordBoardCard("r1", "Acme", null, "v1")
        val other = RecordBoardCard("r2", "Beta", null, "v1")
        val columns = mapOf(
            "Lead" to RecordBoardColumn(2, listOf(card), "next"),
            "Won" to RecordBoardColumn(1, listOf(other), null)
        )
        val moved = RecordBoard.moved(columns, card, "Lead", "Won")
        assertEquals(RecordBoardColumn(1, emptyList(), "next"), moved["Lead"])
        assertEquals(RecordBoardColumn(2, listOf(card, other), null), moved["Won"])
        assertEquals("Won", RecordBoard.columnOf(moved, "r1"))
    }
}
