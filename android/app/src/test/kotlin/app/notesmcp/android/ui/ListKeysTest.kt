package app.notesmcp.android.ui

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.lazy.LazyItemScope
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import app.notesmcp.android.R
import app.notesmcp.android.domain.format.ChangeLine
import app.notesmcp.android.domain.freshness.Freshness
import app.notesmcp.android.domain.model.AgentKey
import app.notesmcp.android.domain.model.AgentRule
import app.notesmcp.android.domain.model.AgentsOverview
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.domain.model.DayCount
import app.notesmcp.android.domain.model.Graph
import app.notesmcp.android.domain.model.GraphNode
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.PaletteEntry
import app.notesmcp.android.domain.model.PinnedNote
import app.notesmcp.android.domain.model.ProjectLoad
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.domain.model.RecentChange
import app.notesmcp.android.domain.model.ReviewContent
import app.notesmcp.android.domain.model.ReviewTab
import app.notesmcp.android.domain.model.SearchResults
import app.notesmcp.android.domain.model.SourceSummary
import app.notesmcp.android.domain.model.TagSummary
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TodayExtras
import app.notesmcp.android.domain.model.WeekNumbers
import app.notesmcp.android.domain.task.SectionKey
import app.notesmcp.android.domain.task.TaskSection
import app.notesmcp.android.domain.task.Upcoming
import app.notesmcp.android.task
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.resourceRows
import app.notesmcp.android.ui.feature.lists.activityRows
import app.notesmcp.android.ui.feature.lists.agentContent
import app.notesmcp.android.ui.feature.lists.archiveRows
import app.notesmcp.android.ui.feature.lists.sourceRows
import app.notesmcp.android.ui.feature.lists.tagRows
import app.notesmcp.android.ui.feature.map.mapRows
import app.notesmcp.android.ui.feature.map.treeRows
import app.notesmcp.android.ui.feature.notes.notesContent
import app.notesmcp.android.ui.feature.projects.CatalogUiState
import app.notesmcp.android.ui.feature.projects.projectRows
import app.notesmcp.android.ui.feature.review.ReviewActionsUiState
import app.notesmcp.android.ui.feature.review.reviewSections
import app.notesmcp.android.ui.feature.search.SearchUiState
import app.notesmcp.android.ui.feature.search.searchRows
import app.notesmcp.android.ui.feature.tasks.BatchUiState
import app.notesmcp.android.ui.feature.tasks.RowSelection
import app.notesmcp.android.ui.feature.tasks.taskSections
import app.notesmcp.android.ui.feature.today.LoadCount
import app.notesmcp.android.ui.feature.today.TodayUiState
import app.notesmcp.android.ui.feature.today.contentItems
import app.notesmcp.android.ui.feature.today.loadCounts
import app.notesmcp.android.ui.feature.today.todayExtraSections
import app.notesmcp.android.ui.feature.upcoming.upcomingRows
import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** Records the keys a list would be built with, so a repeated key fails here instead of crashing on the phone. */
@OptIn(ExperimentalFoundationApi::class)
private class KeyRecorder : LazyListScope {
    val keys = mutableListOf<Any?>()

    override fun item(key: Any?, contentType: Any?, content: @Composable LazyItemScope.() -> Unit) {
        keys += key
    }

    override fun items(
        count: Int,
        key: ((index: Int) -> Any)?,
        contentType: (index: Int) -> Any?,
        itemContent: @Composable LazyItemScope.(index: Int) -> Unit
    ) {
        repeat(count) { keys += key?.invoke(it) }
    }

    override fun stickyHeader(key: Any?, contentType: Any?, content: @Composable LazyItemScope.() -> Unit) {
        keys += key
    }
}

/** Names that equal, or look like, the fixed keys the screens use for headers, buttons and footers. */
private val TRICKY = listOf(
    "new", "empty", "header", "footer", "refresh-error", "sync-all", "empty-all", "summary", "keys-title",
    "rules-title", "title", "controls", "filter", "tabs", "none", "saved", "jump-title", "results-title",
    "changes-title", "sources-title", "due-title", "act-title", "act-empty", "week-title", "overdue-title",
    "later-title", "group-TODAY", "section-Everything", "extras-week", "tag:new", "x-y"
)

private val ANY = { _: String -> }
private val NOTHING = {}

private fun note(id: String) = NoteSummary(id, id, "", "2026-11-23T10:00:00+00:00", "local", false, false, true)

private fun source(name: String) = SourceSummary(name, "", true, 1, "red", "boom", false, null)

private fun change(id: Long, itemId: String) = ChangeEntry(
    id, itemId, itemId, "local", "update", "agent", "2026-11-23T10:00:00+00:00", emptyList(), true, null, false, null
)

private fun node(id: String, parent: String? = null) = GraphNode(id, id, TaskStatus.OPEN, parent, null, 0, 0, "local")

private fun framed(content: LazyListScope.() -> Unit): List<Any?> {
    val recorder = KeyRecorder()
    val state = ResourceState.Content(Unit, Freshness.JustNow, refreshing = false, refreshError = null)
    recorder.resourceRows(state, {}, NOTHING) { content() }
    return recorder.keys
}

private fun listed(content: LazyListScope.() -> Unit): List<Any?> = KeyRecorder().apply(content).keys

private fun assertUnique(keys: List<Any?>, expectedRows: Int) {
    assertTrue("every row has a key: $keys", keys.all { it is String })
    val repeated = keys.groupBy { it }.filterValues { it.size > 1 }.keys
    assertEquals("repeated keys: $repeated", keys.size, keys.toSet().size)
    assertEquals(expectedRows, keys.size)
}

class ListKeysTest {
    @Test
    fun `tags named like the fixed rows of the Tags screen get keys of their own`() {
        val keys = framed { tagRows(TRICKY.map { TagSummary(it, 1) }, {}, ANY, ANY) }
        assertUnique(keys, TRICKY.size + 3)
    }

    @Test
    fun `an empty Tags screen still has unique keys`() {
        assertUnique(framed { tagRows(emptyList(), {}, ANY, ANY) }, 4)
    }

    @Test
    fun `projects with ids like the fixed rows get keys of their own`() {
        val keys = framed { projectRows(TRICKY.map { ProjectSummary(it, it, false) }, true, {}, NOTHING, onOpen = ANY) }
        assertUnique(keys, TRICKY.size + 3)
    }

    @Test
    fun `sources named like the fixed rows get keys of their own`() {
        assertUnique(framed { sourceRows(TRICKY.map(::source), CatalogUiState(), {}) }, TRICKY.size + 3)
    }

    @Test
    fun `archived items with ids like the fixed rows get keys of their own`() {
        assertUnique(framed { archiveRows(TRICKY.map(::note), ANY, ANY) }, TRICKY.size + 2)
    }

    @Test
    fun `activity events get keys of their own`() {
        val events = TRICKY.mapIndexed { index, id -> change(index.toLong(), id) }
        // All on one day: one day heading above the rows.
        assertUnique(framed { activityRows(events.map(ChangeLine::Single), onOpen = ANY) }, TRICKY.size + 3)
    }

    @Test
    fun `a day that comes back later in the feed gets a heading key of its own`() {
        // A folded edit keeps its id but takes a later time, so the days can run 16, 15, 16.
        val events = listOf("2026-12-16", "2026-12-15", "2026-12-16").mapIndexed { index, day ->
            change(index.toLong(), "i$index").copy(at = "${day}T10:00:00+00:00")
        }
        assertUnique(framed { activityRows(events.map(ChangeLine::Single), onOpen = ANY) }, 3 + 3 + 2)
    }

    @Test
    fun `agent keys and rules with the same text do not collide`() {
        val overview = AgentsOverview(
            keys = TRICKY.map { AgentKey(it, it, null, 0, 0, null, null) },
            rules = TRICKY.map { AgentRule(it, it, true) },
            pendingReview = 0,
            changesWeek = 0
        )
        assertUnique(framed { agentContent(overview, CatalogUiState(), {}) }, TRICKY.size * 2 + 5)
    }

    @Test
    fun `a task held up by two blockers is listed under both without a repeated key`() {
        val graph = Graph(
            nodes = listOf(node("a"), node("b"), node("a-b"), node("empty")),
            blocks = listOf("a" to "empty", "b" to "empty", "a-b" to "a", "a" to "b")
        )
        assertUnique(framed { mapRows(graph, ANY) }, 3 + 4 + 2)
    }

    @Test
    fun `tree nodes with ids like the fixed rows get keys of their own`() {
        val graph = Graph(nodes = TRICKY.map { node(it) }, blocks = emptyList())
        assertUnique(framed { treeRows(graph, ANY) }, TRICKY.size + 2)
    }

    @Test
    fun `search results and jump entries with tricky ids get keys of their own`() {
        val results = SearchResults(
            items = TRICKY.map(::note),
            jump = TRICKY.map { PaletteEntry("project", it, it, "", "") },
            fromSavedData = true
        )
        // Items, places, then the saved-data line, the scope tabs and the two headings.
        assertUnique(listed { searchRows(SearchUiState.Results(results), {}) }, TRICKY.size * 2 + 4)
    }

    @Test
    fun `Today sections and extras with tricky ids and repeated project names keep unique keys`() {
        val tasks = TRICKY.map { task(it) }
        val state = TodayUiState.Content(
            date = LocalDate.of(2026, 11, 23),
            actNow = tasks,
            holdingUp = tasks,
            backFromSnooze = tasks,
            freshness = Freshness.JustNow,
            refreshing = false,
            refreshError = null
        )
        val extras = TodayExtras(
            byProject = listOf(ProjectLoad("Same", 1, 0, 0, 0), ProjectLoad("Same", 2, 0, 0, 0)),
            days = listOf(DayCount("2026-11-23", 1, 1)),
            week = WeekNumbers(1, 0, 0, 1),
            recent = List(2) { RecentChange("edited", "x", "x", "2026-11-23T10:00:00+00:00") },
            pinned = TRICKY.map { PinnedNote(it, it) }
        )
        val selection = RowSelection(BatchUiState(), {}, {})
        val keys = listed { contentItems(state, {}, ANY, selection, null) }
        // Nothing due later this week: no See upcoming row.
        assertUnique(keys, 2 + 3 + TRICKY.size * 3)
        val withExtras = listed { contentItems(state, {}, ANY, selection, extras, onOpenProject = ANY) }
        assertEquals(withExtras.size, withExtras.toSet().size)
    }

    @Test
    fun `Today keeps to its lists - pinned notes and recent changes stay on Notes and Activity`() {
        val extras = TodayExtras(
            byProject = emptyList(),
            days = emptyList(),
            week = WeekNumbers(0, 0, 0, 0),
            recent = List(3) { RecentChange("edited", "same", "same", "2026-11-23T10:00:00+00:00") },
            pinned = listOf(PinnedNote("n", "Pinned"))
        )
        assertEquals(emptyList<Any>(), listed { todayExtraSections(extras, ANY, NOTHING) })
    }

    @Test
    fun `Today shows at most three projects under a heading that leads to Insights`() {
        val extras = TodayExtras(
            byProject = List(5) { ProjectLoad("P$it", 1, 0, 0, 0, projectId = "p$it") },
            days = emptyList(),
            week = WeekNumbers(0, 0, 0, 0),
            recent = emptyList(),
            pinned = emptyList()
        )
        val keys = listed { todayExtraSections(extras, ANY, NOTHING) }
        assertEquals(listOf("extras-load-title", "extras-load:0", "extras-load:1", "extras-load:2"), keys)
    }

    @Test
    fun `a project load names only the counts that are not zero`() {
        assertEquals(
            listOf(LoadCount(R.string.today_load_open, 3), LoadCount(R.string.today_load_overdue, 1)),
            loadCounts(ProjectLoad("P", 3, 1, 0, 0))
        )
        assertEquals(emptyList<LoadCount>(), loadCounts(ProjectLoad("P", 0, 0, 0, 0)))
    }

    @Test
    fun `Upcoming groups with tricky ids keep unique keys`() {
        val tasks = TRICKY.map { task(it) }
        val upcoming = Upcoming(tasks, listOf(LocalDate.of(2026, 11, 24) to tasks), tasks)
        val keys = framed { upcomingRows(upcoming, "Overdue", "Later", { it.toString() }, ANY) }
        assertUnique(keys, 2 + 3 + TRICKY.size * 3)
    }

    @Test
    fun `Tasks grouped by projects named like task rows keep unique keys`() {
        val tasks = TRICKY.map { task(it) }
        val sections = TRICKY.map { TaskSection(SectionKey.Project(it), tasks) } +
            TaskSection(SectionKey.Project(null), tasks)
        val keys = listed { taskSections(sections, BatchUiState(), {}, ANY) }
        assertUnique(keys, sections.size * (TRICKY.size + 1))
    }

    @Test
    fun `Inbox rows with tricky ids and source names keep unique keys`() {
        val content = ReviewContent(
            changes = TRICKY.mapIndexed { index, id -> change(index.toLong(), id) },
            sources = TRICKY.map(::source),
            due = TRICKY.map { task(it) }
        )
        val keys = framed { reviewSections(content, ReviewTab.ALL, ANY, ReviewActionsUiState(canWrite = true), {}) }
        // Two frame rows, three headings, Keep all, and the rows.
        assertUnique(keys, 2 + 3 + 1 + TRICKY.size * 3)
    }

    @Test
    fun `Inbox changes nobody can review collapse into one line, reviewable ones never do`() {
        val content = ReviewContent(
            changes = TRICKY.mapIndexed { index, id -> change(index.toLong(), id) },
            sources = emptyList(),
            due = emptyList()
        )
        val readOnly = framed { reviewSections(content, ReviewTab.ALL, ANY, ReviewActionsUiState(), {}) }
        assertUnique(readOnly, 2 + 1 + 1)
        val writable = framed { reviewSections(content, ReviewTab.ALL, ANY, ReviewActionsUiState(canWrite = true), {}) }
        assertUnique(writable, 2 + 1 + 1 + TRICKY.size)
    }

    @Test
    fun `Notes with tricky ids keep unique keys`() {
        val keys = framed { notesContent(TRICKY.map(::note), LocalDate.of(2026, 11, 23), "", ANY, ANY) }
        assertEquals(keys.size, keys.toSet().size)
        assertTrue(keys.size > TRICKY.size)
    }
}
