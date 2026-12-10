package app.notesmcp.android.domain.format

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.junit.runners.Parameterized

/** The cases live in fixtures/linkify_cases.json, which the web's NM.linkify test reads too. */
@RunWith(Parameterized::class)
class LinkifyTest(private val text: String, private val links: List<String>) {
    @Test
    fun `a comment's web addresses are its links, as on the web`() {
        assertEquals(links, Linkify.ranges(text).map { text.substring(it) })
    }

    companion object {
        @JvmStatic
        @Parameterized.Parameters(name = "{0}")
        fun cases(): List<Array<Any>> {
            val raw = checkNotNull(LinkifyTest::class.java.classLoader?.getResource("linkify_cases.json")).readText()
            return Json.parseToJsonElement(raw).jsonObject.getValue("cases").jsonArray.map {
                val case = it.jsonObject
                arrayOf(
                    case.getValue("text").jsonPrimitive.content,
                    case.getValue("links").jsonArray.map { link -> link.jsonPrimitive.content }
                )
            }
        }
    }
}
