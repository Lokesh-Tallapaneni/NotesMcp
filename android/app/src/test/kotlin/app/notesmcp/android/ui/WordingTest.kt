package app.notesmcp.android.ui

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * One name per concept and the same sentences as the web app. The two lists are copies of the web repo's
 * tests/data/wording files (see docs/wording-*.json); each side tests its own copy against what people read.
 */
class WordingTest {
    private val docs = File("../docs")
    private val errors: JsonObject = Json.parseToJsonElement(File(docs, "wording-errors.json").readText()).jsonObject
    private val terms: JsonObject = Json.parseToJsonElement(File(docs, "wording-terms.json").readText()).jsonObject

    /** The text of every string resource, with the placeholders written the way the shared list writes them. */
    private val strings: Map<String, String> by lazy {
        val xml = File("src/main/res/values/strings.xml").readText()
        Regex("<string name=\"([^\"]+)\"[^>]*>(.*?)</string>", RegexOption.DOT_MATCHES_ALL).findAll(xml)
            .associate { it.groupValues[1] to unescape(it.groupValues[2]) }
    }

    private fun unescape(raw: String) = raw.replace("\\'", "'").replace("\\\"", "\"").replace("&amp;", "&")

    private fun sharedForm(text: String) = text.replace(Regex("%\\d\\$[sd]"), "{x}").replace(Regex("\\{\\w+}"), "{x}")

    private val shared = mapOf(
        "server_error" to "error_server",
        "unauthorized" to "error_unauthorized",
        "forbidden_scope" to "error_forbidden",
        "not_found" to "error_not_found",
        "conflict" to "error_conflict",
        "read_only" to "error_read_only_item",
        "rate_limited" to "error_rate_limited",
        "already_reviewed" to "error_already_reviewed",
        "cycle" to "error_cycle",
        "offline" to "error_needs_connection",
        "view_only_key" to "error_view_only_key"
    )

    @Test
    fun `the shared situations say exactly the shared sentences`() {
        shared.forEach { (id, name) ->
            val canonical = sharedForm(errors.getValue(id).jsonPrimitive.content)
            assertEquals(id, canonical, sharedForm(strings.getValue(name)))
        }
    }

    @Test
    fun `every shared id the app maps exists in the shared list`() {
        assertTrue(errors.keys.containsAll(shared.keys))
    }

    @Test
    fun `no banned phrase is written where people read`() {
        val banned: JsonArray = terms.getValue("banned").jsonArray
        val offenders = strings.flatMap { (name, text) ->
            banned.map { it.jsonPrimitive.content }.filter { text.contains(it) }.map { "$name: $it" }
        }
        assertEquals(emptyList<String>(), offenders)
    }
}
