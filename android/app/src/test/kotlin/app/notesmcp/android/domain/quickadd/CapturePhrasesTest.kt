package app.notesmcp.android.domain.quickadd

import java.time.LocalDate
import java.util.Locale
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Test

/** The same reading of a capture line as the server's date parser and the web's NM.parseCapture. */
class CapturePhrasesTest {
    @Test
    fun `each capture line reads as the server and the web read it`() {
        // fixtures/capture_phrases.json also drives tests/core/test_date_phrases.py (server and web).
        val text = checkNotNull(javaClass.classLoader?.getResource("capture_phrases.json")).readText()
        val table = Json.parseToJsonElement(text).jsonObject
        val today = LocalDate.parse(table.getValue("today").jsonPrimitive.content)
        table.getValue("captures").jsonArray.forEach { element ->
            val case = element.jsonObject
            fun field(name: String) = case.getValue(name).takeUnless { it is JsonNull }?.jsonPrimitive?.content
            val line = field("text")!!
            val read = QuickAddParser.parse(line, today)
            val expected = Triple(field("title"), field("date")?.let(LocalDate::parse), field("priority"))
            val actual = Triple(read.title, read.due, read.priority?.name?.lowercase(Locale.ROOT))
            assertEquals(line, expected, actual)
        }
    }
}
