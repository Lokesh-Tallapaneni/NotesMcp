package app.notesmcp.android.domain.record

import app.notesmcp.android.domain.model.RecordFieldDef
import app.notesmcp.android.domain.model.RecordFieldKind
import app.notesmcp.android.domain.model.RecordRef
import java.time.ZoneId
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RecordFormTest {
    private fun field(name: String, kind: RecordFieldKind, block: RecordFieldDef.() -> RecordFieldDef = { this }) =
        RecordFieldDef(name, kind).block()

    private fun text(value: String) = FieldInput.Text(value)

    @Test
    fun `an empty text field is left out and a filled one is sent`() {
        val fields = listOf(field("title", RecordFieldKind.TEXT), field("notes", RecordFieldKind.TEXT))
        val values = RecordForm.collect(fields, mapOf("title" to text("Backend"), "notes" to text("")), null)
        assertEquals(mapOf<String, Any?>("title" to "Backend"), values)
    }

    @Test
    fun `numbers become numbers and anything else stays text for the server to refuse`() {
        val fields = listOf(
            field("a", RecordFieldKind.NUMBER),
            field("b", RecordFieldKind.NUMBER),
            field("c", RecordFieldKind.NUMBER)
        )
        val values = RecordForm.collect(fields, mapOf("a" to text("5"), "b" to text("2.5"), "c" to text("abc")), null)
        assertEquals(mapOf<String, Any?>("a" to 5L, "b" to 2.5, "c" to "abc"), values)
    }

    @Test
    fun `a ticked box is true and an untouched one is left out unless it is required or was set`() {
        val optional = field("remote", RecordFieldKind.BOOLEAN)
        val required = field("active", RecordFieldKind.BOOLEAN) { copy(required = true) }
        assertEquals(
            mapOf<String, Any?>("remote" to true),
            RecordForm.collect(
                listOf(optional),
                mapOf(
                    "remote" to FieldInput.Flag(true)
                ),
                null
            )
        )
        assertEquals(emptyMap<String, Any?>(), RecordForm.collect(listOf(optional), emptyMap(), null))
        assertEquals(mapOf<String, Any?>("active" to false), RecordForm.collect(listOf(required), emptyMap(), null))
        assertEquals(
            mapOf<String, Any?>("remote" to false),
            RecordForm.collect(listOf(optional), mapOf("remote" to FieldInput.Flag(false)), mapOf("remote" to true))
        )
    }

    @Test
    fun `a list takes one item per line and numbers in a number list become numbers`() {
        val words = field("tags", RecordFieldKind.LIST) { copy(item = field("i", RecordFieldKind.TEXT)) }
        val numbers = field("scores", RecordFieldKind.LIST) { copy(item = field("i", RecordFieldKind.NUMBER)) }
        val inputs = mapOf("tags" to text(" a \n\nb\n"), "scores" to text("1\n2.5\nx"))
        assertEquals(
            mapOf<String, Any?>("tags" to listOf("a", "b"), "scores" to listOf(1L, 2.5, "x")),
            RecordForm.collect(listOf(words, numbers), inputs, null)
        )
        assertEquals(emptyMap<String, Any?>(), RecordForm.collect(listOf(words), mapOf("tags" to text("\n \n")), null))
    }

    @Test
    fun `a picked record is sent by id, one or many`() {
        val one = field("company", RecordFieldKind.REFERENCE)
        val many = field("contacts", RecordFieldKind.REFERENCE) { copy(many = true) }
        val inputs = mapOf(
            "company" to FieldInput.Picked(listOf(RecordRef("c1", "Google"))),
            "contacts" to FieldInput.Picked(listOf(RecordRef("k1", "Sam"), RecordRef("k2", "Lee")))
        )
        assertEquals(
            mapOf<String, Any?>("company" to "c1", "contacts" to listOf("k1", "k2")),
            RecordForm.collect(listOf(one, many), inputs, null)
        )
        assertEquals(
            emptyMap<String, Any?>(),
            RecordForm.collect(listOf(one), mapOf("company" to FieldInput.Picked()), null)
        )
    }

    @Test
    fun `a nested group is sent only when something in it is filled`() {
        val address = field("address", RecordFieldKind.OBJECT) {
            copy(fields = listOf(field("city", RecordFieldKind.TEXT), field("zip", RecordFieldKind.TEXT)))
        }
        val filled = mapOf("address" to FieldInput.Group(mapOf("city" to text("Paris"), "zip" to text(""))))
        val empty = mapOf("address" to FieldInput.Group(mapOf("city" to text(""))))
        assertEquals(
            mapOf<String, Any?>("address" to mapOf<String, Any?>("city" to "Paris")),
            RecordForm.collect(listOf(address), filled, null)
        )
        assertEquals(emptyMap<String, Any?>(), RecordForm.collect(listOf(address), empty, null))
    }

    @Test
    fun `emptying a field that had a value clears it with null`() {
        val fields = listOf(field("notes", RecordFieldKind.TEXT), field("title", RecordFieldKind.TEXT))
        val values = RecordForm.collect(
            fields,
            mapOf("notes" to text(""), "title" to text("Kept")),
            mapOf("notes" to "old", "title" to "Kept")
        )
        assertEquals(mapOf<String, Any?>("notes" to null, "title" to "Kept"), values)
    }

    @Test
    fun `an edit form starts with the stored values, the picked records and whole numbers without a decimal`() {
        val fields = listOf(
            field("title", RecordFieldKind.TEXT),
            field("salary", RecordFieldKind.NUMBER),
            field("remote", RecordFieldKind.BOOLEAN),
            field("tags", RecordFieldKind.LIST) { copy(item = field("i", RecordFieldKind.TEXT)) },
            field("company", RecordFieldKind.REFERENCE),
            field("address", RecordFieldKind.OBJECT) { copy(fields = listOf(field("city", RecordFieldKind.TEXT))) }
        )
        val values = mapOf<String, Any?>(
            "title" to "Backend",
            "salary" to 120000.0,
            "remote" to true,
            "tags" to listOf("a", "b"),
            "address" to mapOf("city" to "Paris")
        )
        val picked = mapOf("company" to listOf(RecordRef("c1", "Google")))
        val inputs = RecordForm.initial(fields, values, picked)
        assertEquals(text("Backend"), inputs["title"])
        assertEquals(text("120000"), inputs["salary"])
        assertEquals(FieldInput.Flag(true), inputs["remote"])
        assertEquals(text("a\nb"), inputs["tags"])
        assertEquals(FieldInput.Picked(listOf(RecordRef("c1", "Google"))), inputs["company"])
        assertEquals(FieldInput.Group(mapOf("city" to text("Paris"))), inputs["address"])
    }

    @Test
    fun `collecting an untouched edit form changes nothing`() {
        val fields = listOf(field("title", RecordFieldKind.TEXT), field("salary", RecordFieldKind.NUMBER))
        val values = mapOf<String, Any?>("title" to "Backend", "salary" to 5.0)
        val untouched = RecordForm.collect(fields, RecordForm.initial(fields, values, emptyMap()), values)
        assertEquals(mapOf<String, Any?>("title" to "Backend", "salary" to 5L), untouched)
    }

    @Test
    fun `setting one input replaces only that field, also inside a group`() {
        val start = mapOf(
            "title" to text("a"),
            "address" to FieldInput.Group(mapOf("city" to text("x"), "zip" to text("1")))
        )
        val flat = RecordForm.set(start, listOf("title"), text("b"))
        assertEquals(text("b"), flat["title"])
        val nested = RecordForm.set(start, listOf("address", "city"), text("y"))
        assertEquals(FieldInput.Group(mapOf("city" to text("y"), "zip" to text("1"))), nested["address"])
        assertFalse(nested === start)
        assertTrue(RecordForm.set(emptyMap(), listOf("address", "city"), text("z"))["address"] is FieldInput.Group)
    }

    @Test
    fun `money is sent as an amount with its currency, a comma decimal read as a point`() {
        val fields = listOf(field("price", RecordFieldKind.MONEY))
        val typed = FieldInput.Group(mapOf(RecordForm.AMOUNT to text(" 12,50 "), RecordForm.CURRENCY to text("eur")))
        assertEquals(
            mapOf<String, Any?>("price" to mapOf("amount" to "12.50", "currency" to "EUR")),
            RecordForm.collect(fields, mapOf("price" to typed), null)
        )
        val noAmount = FieldInput.Group(mapOf(RecordForm.CURRENCY to text("EUR")))
        assertEquals(emptyMap<String, Any?>(), RecordForm.collect(fields, mapOf("price" to noAmount), null))
    }

    @Test
    fun `a fixed currency is left for the server to fill`() {
        val fields = listOf(field("price", RecordFieldKind.MONEY) { copy(currency = "EUR") })
        val start = RecordForm.initial(fields, emptyMap(), emptyMap())
        val filled = RecordForm.set(start, listOf("price", RecordForm.AMOUNT), text("3"))
        assertEquals(
            mapOf<String, Any?>("price" to mapOf("amount" to "3", "currency" to "EUR")),
            RecordForm.collect(fields, filled, null)
        )
    }

    @Test
    fun `a percent is typed as a number of percent and sent as a fraction`() {
        val fields = listOf(field("share", RecordFieldKind.PERCENT))
        assertEquals(
            mapOf<String, Any?>("share" to 0.25),
            RecordForm.collect(fields, mapOf("share" to text("25%")), null)
        )
        assertEquals(
            mapOf<String, Any?>("share" to "lots"),
            RecordForm.collect(fields, mapOf("share" to text("lots")), null)
        )
    }

    @Test
    fun `datetimes, web addresses and emails are trimmed and sent as typed`() {
        val fields = listOf(
            field("closes", RecordFieldKind.DATETIME),
            field("site", RecordFieldKind.URL),
            field("mail", RecordFieldKind.EMAIL)
        )
        val inputs = mapOf(
            "closes" to text(" fri 3pm "),
            "site" to text("https://x.example.com "),
            "mail" to text(" a@example.com")
        )
        assertEquals(
            mapOf<String, Any?>("closes" to "fri 3pm", "site" to "https://x.example.com", "mail" to "a@example.com"),
            RecordForm.collect(fields, inputs, null)
        )
    }

    @Test
    fun `an edit form shows a datetime on the server's clock, a percent in percent and money in its parts`() {
        val fields = listOf(
            field("closes", RecordFieldKind.DATETIME),
            field("share", RecordFieldKind.PERCENT),
            field("price", RecordFieldKind.MONEY)
        )
        val stored = mapOf<String, Any?>(
            "closes" to "2026-12-09T09:30:00Z",
            "share" to 0.25,
            "price" to mapOf("amount" to "12.50", "currency" to "USD")
        )
        val inputs = RecordForm.initial(fields, stored, emptyMap(), ZoneId.of("Europe/Berlin"))
        assertEquals(text("2026-12-09 10:30"), inputs["closes"])
        assertEquals(text("25"), inputs["share"])
        assertEquals(
            FieldInput.Group(mapOf(RecordForm.AMOUNT to text("12.50"), RecordForm.CURRENCY to text("USD"))),
            inputs["price"]
        )
        assertEquals(
            mapOf<String, Any?>("closes" to "2026-12-09 10:30", "share" to 0.25, "price" to stored["price"]),
            RecordForm.collect(fields, inputs, stored)
        )
    }

    /** What an edit of [stored] writes once [edits] were typed into the form. */
    private fun edited(
        fields: List<RecordFieldDef>,
        stored: Map<String, Any?>,
        vararg edits: Pair<List<String>, FieldInput>
    ): Map<String, Any?> {
        val opened = RecordForm.initial(fields, stored, emptyMap())
        val typed = edits.fold(opened) { inputs, (path, input) -> RecordForm.set(inputs, path, input) }
        return RecordForm.collect(fields, RecordForm.changed(fields, typed, opened), stored)
    }

    @Test
    fun `an edit never sends a stored value the form cannot show`() {
        val fields = listOf(
            field("title", RecordFieldKind.TEXT),
            field("stage", RecordFieldKind.ENUM) { copy(options = listOf("open", "won")) },
            field("size", RecordFieldKind.NUMBER),
            field("remote", RecordFieldKind.BOOLEAN),
            field("price", RecordFieldKind.MONEY),
            field("tags", RecordFieldKind.LIST) { copy(item = field("i", RecordFieldKind.TEXT)) },
            field("company", RecordFieldKind.REFERENCE),
            field("closes", RecordFieldKind.DATETIME)
        )
        val stored = mapOf<String, Any?>(
            "title" to "Backend",
            "stage" to "lost",
            "size" to "about ten",
            "remote" to "yes",
            "price" to "12 euros",
            "tags" to "one tag",
            "company" to "c1",
            "closes" to "2026-12-09T09:30:45Z"
        )
        assertEquals(mapOf<String, Any?>("title" to "Lead"), edited(fields, stored, listOf("title") to text("Lead")))
    }

    @Test
    fun `a field that was emptied is still cleared by an edit`() {
        val fields = listOf(field("notes", RecordFieldKind.TEXT), field("title", RecordFieldKind.TEXT))
        val stored = mapOf<String, Any?>("notes" to "old", "title" to "Kept")
        assertEquals(mapOf<String, Any?>("notes" to null), edited(fields, stored, listOf("notes") to text("")))
    }

    @Test
    fun `changing one field of a group keeps what is stored in the others`() {
        val office = field("office", RecordFieldKind.OBJECT) {
            copy(
                fields = listOf(
                    field("city", RecordFieldKind.TEXT),
                    field("opened", RecordFieldKind.DATETIME),
                    field("zip", RecordFieldKind.TEXT)
                )
            )
        }
        val stored = mapOf<String, Any?>(
            "office" to mapOf("city" to "Paris", "opened" to "2026-12-09T09:30:45Z", "zip" to "75001")
        )
        val sent = edited(
            listOf(office),
            stored,
            listOf("office", "city") to text("Lyon"),
            listOf("office", "zip") to text("")
        )
        val kept = mapOf("city" to "Lyon", "opened" to "2026-12-09T09:30:45Z")
        assertEquals(mapOf<String, Any?>("office" to kept), sent)
    }

    @Test
    fun `an unreadable date or number is sent as typed for the server to refuse, never as empty`() {
        val fields = listOf(
            field("day", RecordFieldKind.DATE),
            field("a", RecordFieldKind.NUMBER),
            field("b", RecordFieldKind.NUMBER)
        )
        val inputs = mapOf("day" to text("31/12"), "a" to text("NaN"), "b" to text("5d"))
        assertEquals(
            mapOf<String, Any?>("day" to "31/12", "a" to "NaN", "b" to "5d"),
            RecordForm.collect(fields, inputs, null)
        )
    }
}
