package app.notesmcp.android.data.remote

import app.notesmcp.android.data.mapper.toSyncedItem
import app.notesmcp.android.data.remote.dto.ActivityDto
import app.notesmcp.android.data.remote.dto.ItemPageDto
import app.notesmcp.android.data.remote.dto.NavCountsDto
import app.notesmcp.android.data.remote.dto.ProjectListDto
import app.notesmcp.android.data.remote.dto.ProjectPeopleDto
import app.notesmcp.android.data.remote.dto.ReviewDto
import app.notesmcp.android.data.remote.dto.SourceListDto
import app.notesmcp.android.data.remote.dto.TagListDto
import app.notesmcp.android.data.remote.dto.TaskListDto
import app.notesmcp.android.data.remote.dto.TasksByProjectDto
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
        assertNotNull(page.nextCursor)
        assertEquals("local", page.items.first().source)
    }

    @Test
    fun `project people parse with what the project allows`() {
        val people = parse("projects_people", ProjectPeopleDto.serializer())
        assertEquals(listOf("Ana Lima", "Sam Okafor"), people.items.map { it.name })
        assertTrue(people.canAssign)
        assertTrue(people.canAdd)
        assertNull(people.note)
    }

    @Test
    fun `item page last page has no cursor`() {
        val page = parse("find_items_notes_compact", ItemPageDto.serializer())
        assertNull(page.nextCursor)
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
        assertEquals(1, parse("nav_counts", NavCountsDto.serializer()).agents)
        assertEquals(3, parse("projects_list", ProjectListDto.serializer()).projects.size)
        assertEquals("backend", parse("tags_list", TagListDto.serializer()).tags.first().name)
        assertEquals("local", parse("sources", SourceListDto.serializer()).items.first().name)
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

    @Test
    fun `a change to an item that no longer exists still decodes, with the defaults for its title and source`() {
        val json = """{"total":1,"items":[{"id":7,"item_id":"gone","item_title":null,"source":null,
            "op":"update_item","actor":"bot","at":"2026-11-15T10:00:00+00:00","diff":null}]}"""
        val inbox = ApiClient.defaultJson.decodeFromString(ReviewDto.serializer(), json)
        assertEquals("", inbox.changes.single().itemTitle)
        assertEquals("local", inbox.changes.single().source)
    }

    @Test
    fun `an activity feed with one purged item does not lose the other rows`() {
        val json = """{"next_cursor":null,"items":[
            {"id":1,"item_id":"a","item_title":"Kept","source":"local","op":"add_item"},
            {"id":2,"item_id":"b","item_title":null,"source":null,"op":"refused:archive_item:write","refused":true}]}"""
        val feed = ApiClient.defaultJson.decodeFromString(ActivityDto.serializer(), json)
        assertEquals(listOf("Kept", ""), feed.events.map { it.itemTitle })
    }

    @Test
    fun `a missing field and a plain value still decode as before`() {
        val json = """{"total":1,"items":[{"id":3,"item_id":"x","item_title":"Plan","op":"set_due"}]}"""
        val change = ApiClient.defaultJson.decodeFromString(ReviewDto.serializer(), json).changes.single()
        assertEquals("Plan", change.itemTitle)
        assertEquals("local", change.source)
    }

    @Test
    fun `a task that was finished while snoozed stays done when it comes back in the woken list`() {
        val json = """{"date":"2026-11-15","back_from_snooze":[
            {"id":"a","title":"Finished while snoozed","source":"local","done":true},
            {"id":"b","title":"Still open","source":"local","done":false}]}"""
        val today = ApiClient.defaultJson.decodeFromString(TodayDto.serializer(), json)
        val synced = today.backFromSnooze.map { it.toSyncedItem(1L).item.done }
        assertEquals(listOf(true, false), synced)
    }

    @Test
    fun `an older server that sends no done flag is read as not done, as before`() {
        val json = """{"date":"2026-11-15","back_from_snooze":[{"id":"a","title":"Old shape","source":"local"}]}"""
        val today = ApiClient.defaultJson.decodeFromString(TodayDto.serializer(), json)
        assertEquals(false, today.backFromSnooze.single().toSyncedItem(1L).item.done)
    }

    @Test
    fun `newer servers' overdue cap, tab counts and per-project counts parse, and older answers still do`() {
        val today = ApiClient.defaultJson.decodeFromString(
            TodayDto.serializer(),
            """{"date":"2026-11-26","act_now":[],"overdue_total":340,"overdue_hidden":240}"""
        )
        assertEquals(340, today.overdueTotal)
        assertEquals(240, today.overdueHidden)
        val oldToday = ApiClient.defaultJson.decodeFromString(TodayDto.serializer(), """{"date":"2026-11-26"}""")
        assertNull(oldToday.overdueTotal)
        assertEquals(0, oldToday.overdueHidden)
        val tasks = ApiClient.defaultJson.decodeFromString(
            TaskListDto.serializer(),
            """{"items":[],"next_cursor":"c1","tab_counts":{"all":2612,"overdue":340,"today":12,"waiting":40,"nodue":900}}"""
        )
        assertEquals(2612, tasks.tabCounts?.get("all"))
        assertNull(ApiClient.defaultJson.decodeFromString(TaskListDto.serializer(), """{"items":[]}""").tabCounts)
        val byProject = ApiClient.defaultJson.decodeFromString(
            TasksByProjectDto.serializer(),
            """{"open_tasks":5,"projects":{"p1":{"open":5,"overdue":1,"waiting":0,"dated":3,"next_due":null,"source":"local"}}}"""
        )
        assertEquals(5, byProject.projects["p1"]?.open)
    }

    @Test
    fun `nav counts say how the server chose its zone, and older servers still parse`() {
        val counts = ApiClient.defaultJson.decodeFromString(
            NavCountsDto.serializer(),
            """{"inbox":0,"timezone":"UTC","timezone_source":"fallback"}"""
        )
        assertEquals("fallback", counts.timezoneSource)
        assertNull(ApiClient.defaultJson.decodeFromString(NavCountsDto.serializer(), """{"inbox":0}""").timezoneSource)
    }
}
