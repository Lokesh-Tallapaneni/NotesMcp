package app.notesmcp.android.data.remote

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SavedViewBodyTest {
    private fun state(body: String) = Json.parseToJsonElement(body).jsonObject.getValue("state").jsonObject

    @Test
    fun `the switches go out as booleans, which is the only form the server accepts`() {
        val sent = state(savedViewBody("Mine", mapOf("tab" to "today", "mine" to "true", "showDone" to "false")))
        assertTrue(sent.getValue("mine").jsonPrimitive.boolean)
        assertFalse(sent.getValue("showDone").jsonPrimitive.boolean)
    }

    @Test
    fun `other choices stay text and the name is kept`() {
        val body = savedViewBody("Sprint", mapOf("tab" to "overdue", "group" to "status", "q" to "pay"))
        assertEquals("Sprint", Json.parseToJsonElement(body).jsonObject.getValue("name").jsonPrimitive.content)
        assertEquals("overdue", state(body).getValue("tab").jsonPrimitive.content)
        assertEquals("pay", state(body).getValue("q").jsonPrimitive.content)
        assertFalse(state(body).containsKey("mine"))
    }
}
