package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.Fixtures
import app.notesmcp.android.data.remote.dto.ActivityDto
import app.notesmcp.android.data.remote.dto.ActivityEventDto
import app.notesmcp.android.data.remote.dto.ChangeEventDto
import app.notesmcp.android.data.remote.dto.ReviewDto
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ChangeEventMapperTest {
    private val json = Json { ignoreUnknownKeys = true }

    private fun entry(body: String) = json.decodeFromString(ChangeEventDto.serializer(), body).toEntry()

    @Test
    fun `a created item's preview says whether it is a task`() {
        val task = entry("""{"id":1,"item_id":"a","op":"add_item","preview":{"is_task":true,"title":"Book dentist"}}""")
        val note = entry("""{"id":2,"item_id":"b","op":"add_item","preview":{"is_task":false}}""")
        assertEquals(true, task.isTask)
        assertEquals(false, note.isTask)
    }

    @Test
    fun `a change without a preview does not say`() {
        assertNull(entry("""{"id":3,"item_id":"c","op":"set_body"}""").isTask)
    }

    @Test
    fun `the entry's own is_task is read, and null stays null`() {
        val task = entry("""{"id":4,"item_id":"d","op":"set_due","is_task":true}""")
        val note = entry("""{"id":5,"item_id":"e","op":"set_body","is_task":false}""")
        val gone = entry("""{"id":6,"item_id":"f","op":"set_body","is_task":null}""")
        assertEquals(true, task.isTask)
        assertEquals(false, note.isTask)
        assertNull(gone.isTask)
    }

    @Test
    fun `the entry's is_task wins over the preview`() {
        val both = entry("""{"id":7,"item_id":"g","op":"add_item","is_task":false,"preview":{"is_task":true}}""")
        assertEquals(false, both.isTask)
    }

    @Test
    fun `an activity event reads is_task the same way`() {
        fun activity(body: String) = json.decodeFromString(ActivityEventDto.serializer(), body).toEntry()
        assertEquals(true, activity("""{"id":1,"item_id":"a","op":"add_item","is_task":true}""").isTask)
        assertEquals(false, activity("""{"id":2,"item_id":"b","op":"add_item","is_task":false}""").isTask)
        assertNull(activity("""{"id":3,"item_id":"c","op":"add_item","is_task":null}""").isTask)
        assertNull(activity("""{"id":4,"item_id":"d","op":"add_item"}""").isTask)
    }

    @Test
    fun `the captured responses carry is_task on every entry`() {
        val inbox = Fixtures.load("inbox_changes").let { json.decodeFromString(ReviewDto.serializer(), it) }
        val feed = Fixtures.load("activity_feed").let { json.decodeFromString(ActivityDto.serializer(), it) }
        assertEquals(listOf(false, true, true, true, true, null), inbox.changes.map { it.isTask })
        assertEquals(true, feed.events.any { it.isTask == true })
        assertEquals(true, feed.events.any { it.isTask == false })
        assertEquals(true, feed.events.any { it.isTask == null })
    }
}
