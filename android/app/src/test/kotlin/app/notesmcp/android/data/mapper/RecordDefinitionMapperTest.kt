package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Fixtures
import app.notesmcp.android.data.remote.dto.RecordTypeDefinitionDto
import app.notesmcp.android.domain.model.RecordFieldKind
import kotlinx.serialization.SerializationException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class RecordDefinitionMapperTest {
    private val json = ApiClient.defaultJson

    private fun parse(text: String) = json.decodeFromString(RecordTypeDefinitionDto.serializer(), text)

    @Test
    fun `a definition keeps each field's kind, rules and order`() {
        val def = parse(
            """{"name":"Job","shown_fields":["title"],"fields":[
              {"name":"title","kind":"text","required":true},
              {"name":"notes","kind":"text","long":true},
              {"name":"status","kind":"enum","options":["applied","offer"]},
              {"name":"salary","kind":"number","minimum":1},
              {"name":"company","kind":"reference","target_type":"Company"},
              {"name":"tags","kind":"list","item":{"name":"item","kind":"text"}},
              {"name":"contacts","kind":"list","item":{"name":"item","kind":"reference","target_type":"Contact"}},
              {"name":"address","kind":"object","fields":[{"name":"city","kind":"text"}]}]}"""
        ).toDefinition()
        assertEquals("Job", def.name)
        assertEquals(listOf("title"), def.shownFields)
        assertEquals(
            listOf("title", "notes", "status", "salary", "company", "tags", "contacts", "address"),
            def.fields.map { it.name }
        )
        assertTrue(def.fields[0].required)
        assertTrue(def.fields[1].long)
        assertEquals(listOf("applied", "offer"), def.fields[2].options)
        assertEquals(RecordFieldKind.REFERENCE, def.fields[4].kind)
        assertEquals("Company", def.fields[4].referenceTarget)
        assertEquals(RecordFieldKind.TEXT, def.fields[5].item?.kind)
        assertEquals("city", def.fields[7].fields.single().name)
    }

    @Test
    fun `a reference field and a list of references both pick records`() {
        val def = parse(
            """{"name":"T","fields":[
              {"name":"one","kind":"reference","target_type":"A"},
              {"name":"many","kind":"reference","target_type":"A","many":true},
              {"name":"list","kind":"list","item":{"name":"i","kind":"reference","target_type":"B"}},
              {"name":"plain","kind":"list","item":{"name":"i","kind":"text"}}]}"""
        ).toDefinition()
        val (one, many, list, plain) = def.fields
        assertTrue(one.picksRecords && !one.picksMany)
        assertTrue(many.picksRecords && many.picksMany)
        assertTrue(list.picksRecords && list.picksMany)
        assertEquals("B", list.referenceTarget)
        assertFalse(plain.picksRecords)
    }

    @Test
    fun `a field kind the phone does not know fails loudly`() {
        try {
            parse("""{"name":"T","fields":[{"name":"x","kind":"hologram"}]}""").toDefinition()
            fail("expected an error")
        } catch (expected: SerializationException) {
            assertTrue(expected.message.orEmpty().contains("hologram"))
        }
    }

    @Test
    fun `the recorded record type keeps the new kinds with their currency and decimals`() {
        val def = parse(Fixtures.load("record_type_deal")).toDefinition()
        val byName = def.fields.associateBy { it.name }
        assertEquals(RecordFieldKind.DATETIME, byName.getValue("closes").kind)
        assertEquals(RecordFieldKind.URL, byName.getValue("site").kind)
        assertEquals(RecordFieldKind.EMAIL, byName.getValue("contact").kind)
        assertEquals("EUR", byName.getValue("price").currency)
        assertEquals(null, byName.getValue("any_price").currency)
        // A money field with no fixed currency cannot be compared, so the server offers neither filter nor sort.
        assertEquals(listOf("contains", "eq", "ne"), def.filterable.getValue("name"))
        assertEquals(false, "any_price" in def.filterable)
        assertEquals(false, "any_price" in def.sortable)
        assertEquals(true, "share" in def.sortable)
        assertEquals(RecordFieldKind.PERCENT, byName.getValue("share").kind)
        assertEquals(1, byName.getValue("share").precision)
    }
}
