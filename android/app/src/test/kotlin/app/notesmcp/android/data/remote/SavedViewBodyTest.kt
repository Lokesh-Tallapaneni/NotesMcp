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
        val choices = mapOf("tab" to "today", "mine" to "true", "showDone" to "false")
        val sent = state(savedViewBody("Mine", choices, idempotencyKey = "k1"))
        assertTrue(sent.getValue("mine").jsonPrimitive.boolean)
        assertFalse(sent.getValue("showDone").jsonPrimitive.boolean)
    }

    @Test
    fun `other choices stay text and the name is kept`() {
        val choices = mapOf("tab" to "overdue", "group" to "status", "q" to "pay")
        val body = savedViewBody("Sprint", choices, idempotencyKey = "k2")
        assertEquals("Sprint", Json.parseToJsonElement(body).jsonObject.getValue("name").jsonPrimitive.content)
        assertEquals("k2", Json.parseToJsonElement(body).jsonObject.getValue("idempotency_key").jsonPrimitive.content)
        assertEquals("overdue", state(body).getValue("tab").jsonPrimitive.content)
        assertEquals("pay", state(body).getValue("q").jsonPrimitive.content)
        assertFalse(state(body).containsKey("mine"))
    }

    @Test
    fun `a view made on the phone is saved on the Tasks page`() {
        val body = Json.parseToJsonElement(savedViewBody("Sprint", emptyMap(), idempotencyKey = "k3")).jsonObject
        assertEquals("tasks", body.getValue("scope").jsonPrimitive.content)
    }
}
