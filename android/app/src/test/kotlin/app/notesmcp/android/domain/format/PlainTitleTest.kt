package app.notesmcp.android.domain.format

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.junit.runners.Parameterized

/** The cases live in fixtures/plain_titles.json, which the web's NM.plainTitle test reads too. */
@RunWith(Parameterized::class)
class PlainTitleTest(private val raw: String, private val plain: String) {
    @Test
    fun `a title reads as plain text, as on the web`() {
        assertEquals(plain, Markdown.plainTitle(raw))
    }

    companion object {
        @JvmStatic
        @Parameterized.Parameters(name = "{0}")
        fun cases(): List<Array<String>> {
            val text = checkNotNull(PlainTitleTest::class.java.classLoader?.getResource("plain_titles.json")).readText()
            return Json.parseToJsonElement(text).jsonObject.getValue("cases").jsonArray.map {
                val case = it.jsonObject
                arrayOf(case.getValue("raw").jsonPrimitive.content, case.getValue("plain").jsonPrimitive.content)
            }
        }
    }
}
