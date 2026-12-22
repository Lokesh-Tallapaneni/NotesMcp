package app.notesmcp.android.data.outbox

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.domain.outbox.ChangeKind
import app.notesmcp.android.domain.outbox.Problem
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test

/**
 * A change queued offline carries the version of the item it was made on, so a replay days later cannot overwrite
 * what another device changed since; the server answers stale_write and the person chooses.
 */
class QueuedChangePatchTest {
    private val base = "2026-12-18T09:00:00+00:00"

    private fun change(kind: ChangeKind, value: String? = null, expected: String? = base, force: Boolean = false) =
        ItemChangePayload("i1", "Pay rent", kind.name, value, force = force, expectedUpdatedAt = expected)

    private fun wire(change: ItemChangePayload) =
        Json.parseToJsonElement(change.toPatch().encode(ApiClient.defaultJson)).jsonObject

    @Test
    fun `every queued kind sends the version it was made on`() {
        ChangeKind.entries.forEach { kind ->
            val sent = wire(change(kind, value = "2026-12-20T09:00:00+00:00"))
            assertEquals(kind.name, base, sent["expected_updated_at"]?.jsonPrimitive?.content)
        }
    }

    @Test
    fun `each kind writes its own field`() {
        assertEquals("true", wire(change(ChangeKind.COMPLETE))["done"].toString())
        assertEquals("false", wire(change(ChangeKind.REOPEN))["done"].toString())
        assertEquals("\"2026-12-20\"", wire(change(ChangeKind.SET_DUE, "2026-12-20"))["due"].toString())
        assertEquals("null", wire(change(ChangeKind.CLEAR_DUE))["due"].toString())
        assertEquals(
            "\"2026-12-20T09:00:00+00:00\"",
            wire(change(ChangeKind.SNOOZE, "2026-12-20T09:00:00+00:00"))["snoozed_until"].toString()
        )
        assertEquals("null", wire(change(ChangeKind.UNSNOOZE))["snoozed_until"].toString())
        assertEquals("true", wire(change(ChangeKind.COMPLETE, force = true))["force"].toString())
    }

    @Test
    fun `a change queued before versions were kept, or applied anyway, sends none`() {
        assertFalse("expected_updated_at" in wire(change(ChangeKind.COMPLETE, expected = null)))
    }

    @Test
    fun `an old row without the field still reads`() {
        val old = """{"itemId":"i1","itemTitle":"Pay rent","kind":"COMPLETE"}"""
        assertNull(Json.decodeFromString(ItemChangePayload.serializer(), old).expectedUpdatedAt)
    }

    @Test
    fun `a change refused as stale says it changed elsewhere, and survives storage`() {
        val problem = problemFor(AppError.Conflict("changed"), createStep = false, change = true)
        assertEquals(Problem.ChangedElsewhere, problem)
        assertEquals(Problem.ChangedElsewhere, Problem.decode(Problem.encode(Problem.ChangedElsewhere)))
    }

    @Test
    fun `a conflict on a create keeps its own meaning`() {
        assertEquals(Problem.Conflict("dup"), problemFor(AppError.Conflict("dup"), createStep = false))
    }
}
