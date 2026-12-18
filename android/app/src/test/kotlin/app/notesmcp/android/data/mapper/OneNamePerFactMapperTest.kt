package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Fixtures
import app.notesmcp.android.data.remote.dto.ActivityDto
import app.notesmcp.android.data.remote.dto.HistoryDto
import app.notesmcp.android.data.remote.dto.ItemDto
import app.notesmcp.android.data.remote.dto.ReviewDto
import app.notesmcp.android.data.remote.dto.SourceListDto
import app.notesmcp.android.data.remote.dto.TaskListDto
import app.notesmcp.android.domain.model.ActorKind
import kotlinx.serialization.DeserializationStrategy
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class OneNamePerFactMapperTest {
    private fun <T> decode(text: String, strategy: DeserializationStrategy<T>): T =
        ApiClient.defaultJson.decodeFromString(strategy, text)

    @Test
    fun `a task row names its project and tags as the item view does`() {
        val tasks = decode(Fixtures.load("tasks_view"), TaskListDto.serializer()).tasks.map { it.toTaskSummary() }
        val first = tasks.first()
        assertEquals("Payments revamp", first.projectName)
        assertEquals(listOf("backend"), first.tags)
    }

    @Test
    fun `a task row without project or tags maps to none`() {
        val row = """{"items":[{"id":"a","title":"T","status":"open","source":"local",""" +
            """"project_name":null,"tag_names":[]}]}"""
        val task = decode(row, TaskListDto.serializer()).tasks.single().toTaskSummary()
        assertNull(task.projectName)
        assertTrue(task.tags.isEmpty())
    }

    @Test
    fun `the activity feed pages by its next cursor`() {
        val feed = decode(Fixtures.load("activity_feed"), ActivityDto.serializer())
        assertEquals("recorded-50", feed.nextCursor)
        assertTrue(feed.events.isNotEmpty())
        val last = decode("""{"next_cursor":null,"limit":50,"items":[]}""", ActivityDto.serializer())
        assertNull(last.nextCursor)
    }

    @Test
    fun `an activity entry names its actor from actor alone`() {
        val json = """{"next_cursor":null,"items":[{"id":1,"item_id":"i","op":"add_item","actor":"Claude agent",""" +
            """"actor_kind":"agent","is_agent":true}]}"""
        val entry = decode(json, ActivityDto.serializer()).events.single().toEntry()
        assertEquals("Claude agent", entry.actor)
        assertTrue(entry.isAgent)
    }

    @Test
    fun `an inbox entry takes is_agent from the server`() {
        val inbox = decode(Fixtures.load("inbox_changes"), ReviewDto.serializer()).toPendingChanges()
        assertTrue(inbox.changes.all { it.isAgent })
        val person = """{"total":1,"items":[{"id":1,"item_id":"i","op":"update","actor":"me","is_agent":false}]}"""
        assertFalse(decode(person, ReviewDto.serializer()).toPendingChanges().changes.single().isAgent)
    }

    @Test
    fun `a history change names its actor from actor`() {
        val json = """{"items":[{"op":"set_due","actor":"Claude agent","at":"t","actor_kind":"agent"}]}"""
        val change = decode(json, HistoryDto.serializer()).toChanges().single()
        assertEquals("Claude agent", change.actor)
        assertEquals(ActorKind.AGENT, change.kind)
    }

    @Test
    fun `a pinned item carries when it was pinned`() {
        val note = decode(
            """{"id":"n","title":"t","source":"local","body":"","is_task":false,"done":false,""" +
                """"created_at":"x","updated_at":"x",""" +
                """"pinned":true,"pinned_at":"2026-11-12T08:00:00+00:00"}""",
            ItemDto.serializer()
        ).toNoteSummary()
        assertEquals("2026-11-12T08:00:00+00:00", note.pinnedAt)
    }

    @Test
    fun `a source card carries one state and the light follows it`() {
        fun card(state: String, remote: Boolean = true) =
            decode(
                """{"items":[{"name":"s","is_remote":$remote,"state":"$state","error":null}]}""",
                SourceListDto.serializer()
            ).items.single().toSummary()
        val ok = card("ok")
        assertEquals("green", ok.health)
        assertFalse(ok.unconfigured)
        assertEquals("amber", card("stale").health)
        assertEquals("red", card("failing").health)
        assertEquals("grey", card("never_synced").health)
        val unset = card("not_configured")
        assertTrue(unset.unconfigured)
        assertEquals("green", card("ok", remote = false).health)
    }

    @Test
    fun `the recorded sources card reads as healthy`() {
        val summary = decode(Fixtures.load("sources"), SourceListDto.serializer()).items.single().toSummary()
        assertEquals("green", summary.health)
        assertFalse(summary.unconfigured)
        assertEquals("Local notes", summary.title)
        assertEquals("MD", summary.shortCode)
    }
}
