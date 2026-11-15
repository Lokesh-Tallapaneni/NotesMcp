package app.notesmcp.android.data.remote

import app.notesmcp.android.data.remote.dto.ItemPageDto
import app.notesmcp.android.data.remote.dto.NavCountsDto
import app.notesmcp.android.data.remote.dto.ProjectListDto
import app.notesmcp.android.data.remote.dto.SourceListDto
import app.notesmcp.android.data.remote.dto.TagListDto
import app.notesmcp.android.data.remote.dto.TaskListDto
import app.notesmcp.android.data.remote.dto.TodayDto
import app.notesmcp.android.data.remote.dto.WhoamiDto
import kotlinx.serialization.DeserializationStrategy
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class DtoParsingTest {
    private fun <T> parse(fixture: String, strategy: DeserializationStrategy<T>): T =
        ApiClient.defaultJson.decodeFromString(strategy, Fixtures.load(fixture))

    @Test
    fun `item page keeps paging fields`() {
        val page = parse("find_items_page1_limit5", ItemPageDto.serializer())
        assertEquals(5, page.items.size)
        assertTrue(page.hasMore)
        assertNotNull(page.nextCursor)
        assertEquals("local", page.items.first().source)
    }

    @Test
    fun `item page last page has no cursor`() {
        val page = parse("find_items_notes_compact", ItemPageDto.serializer())
        assertFalse(page.hasMore)
    }

    @Test
    fun `today groups parse with overdue days`() {
        val today = parse("today_view", TodayDto.serializer())
        assertTrue(today.actNow.isNotEmpty())
        assertEquals("overdue", today.actNow.first().status)
        assertEquals(5, today.actNow.first().daysOverdue)
    }

    @Test
    fun `task list carries counts and priority`() {
        val tasks = parse("tasks_view", TaskListDto.serializer())
        assertTrue(tasks.tasks.isNotEmpty())
        assertTrue(tasks.counts.isNotEmpty())
        assertNull(tasks.tasks.first { it.title == "Collect PCI evidence for the audit" }.priority)
    }

    @Test
    fun `whoami without scope and kind parses as unknown`() {
        val who = parse("agents_whoami_write", WhoamiDto.serializer())
        assertEquals("dBptRSll", who.prefix)
        assertNull(who.scope)
        assertNull(who.kind)
    }

    @Test
    fun `unregistered whoami has no display name`() {
        val who = parse("agents_whoami_read", WhoamiDto.serializer())
        assertNull(who.displayName)
        assertFalse(who.registered)
    }

    @Test
    fun `nav counts projects tags and sources parse`() {
        assertEquals(10, parse("nav_counts", NavCountsDto.serializer()).inbox)
        assertEquals(3, parse("projects_list", ProjectListDto.serializer()).projects.size)
        assertEquals("backend", parse("tags_list", TagListDto.serializer()).tags.first().name)
        assertEquals("local", parse("sources", SourceListDto.serializer()).sources.first().name)
    }

    @Test
    fun `today parses when tasks are back from snooze and those rows carry only an id title and source`() {
        val today = ApiClient.defaultJson.decodeFromString(
            TodayDto.serializer(),
            Fixtures.load("today_view_back_from_snooze")
        )
        assertTrue(today.backFromSnooze.isNotEmpty())
        assertEquals("local", today.actNow.first().source)
        assertTrue(today.backFromSnooze.all { it.id.isNotBlank() && it.title.isNotBlank() })
    }
}
