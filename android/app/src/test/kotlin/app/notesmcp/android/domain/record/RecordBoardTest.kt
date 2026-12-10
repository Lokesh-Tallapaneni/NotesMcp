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
    fun `every field reads a No value and an Other values column after its options`() {
        assertEquals(listOf("Lead", "Won", "", RecordBoard.OTHER), RecordBoard.keys(stage))
        assertEquals(listOf("S", "L", "", RecordBoard.OTHER), RecordBoard.keys(size))
    }

    @Test
    fun `No value always shows on an optional field, and the extra columns only while a record is in them`() {
        val empty = RecordBoardColumn(0, emptyList(), null)
        val none = mapOf("" to empty, RecordBoard.OTHER to empty)
        assertEquals(listOf("Lead", "Won", ""), RecordBoard.shown(stage, none))
        assertEquals(listOf("S", "L"), RecordBoard.shown(size, none))
        val some = mapOf("" to empty.copy(total = 1), RecordBoard.OTHER to empty.copy(total = 2))
        assertEquals(listOf("S", "L", "", RecordBoard.OTHER), RecordBoard.shown(size, some))
    }

    @Test
    fun `Other values reads every value outside the options and leaves the empty ones to No value`() {
        assertEquals(
            listOf(Triple("stage", "ne", "Lead"), Triple("stage", "ne", "Won")),
            RecordBoard.filters(stage, RecordBoard.OTHER)
        )
        val stray = RecordBoardCard("r1", "Acme", null, "v1", value = "Lost")
        val blank = RecordBoardCard("r2", "Beta", null, "v1", value = null)
        val columns = RecordBoard.settled(
            mapOf(
                "" to RecordBoardColumn(1, listOf(blank), null),
                RecordBoard.OTHER to RecordBoardColumn(2, listOf(stray, blank), null)
            )
        )
        assertEquals(RecordBoardColumn(1, listOf(stray), null), columns[RecordBoard.OTHER])
        assertEquals(listOf(stray), RecordBoard.kept(RecordBoard.OTHER, listOf(stray, blank)))
        assertEquals(listOf(stray, blank), RecordBoard.kept("Lead", listOf(stray, blank)))
    }

    @Test
    fun `a move into Other values, or a required field into No value, is refused before it is sent`() {
        assertEquals(RecordBoard.Refusal.PICK_AN_OPTION, RecordBoard.refusal(stage, RecordBoard.OTHER))
        assertEquals(RecordBoard.Refusal.REQUIRED, RecordBoard.refusal(size, ""))
        assertNull(RecordBoard.refusal(stage, ""))
        assertNull(RecordBoard.refusal(size, "L"))
    }

    @Test
    fun `the asked field is used while the type still has it, else the first enum`() {
        assertEquals("size", RecordBoard.fieldFor(deal, "size")?.name)
        assertEquals("stage", RecordBoard.fieldFor(deal, "gone")?.name)
        assertNull(RecordBoard.fieldFor(deal.copy(fields = deal.fields.take(1)), null))
    }

    @Test
    fun `a column reads its value, or the empty field, with each row's version`() {
        assertEquals(listOf(Triple("stage", "eq", "Won")), RecordBoard.filters(stage, "Won"))
        assertEquals("is_empty", RecordBoard.filters(stage, "").single().second)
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
