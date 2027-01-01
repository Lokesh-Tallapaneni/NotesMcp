package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Fixtures
import app.notesmcp.android.data.remote.dto.ActivityDto
import app.notesmcp.android.data.remote.dto.AgentKeysDto
import app.notesmcp.android.data.remote.dto.AgentRulesDto
import app.notesmcp.android.data.remote.dto.CommentsDto
import app.notesmcp.android.data.remote.dto.GraphDto
import app.notesmcp.android.data.remote.dto.GraphPageDto
import app.notesmcp.android.data.remote.dto.HistoryDto
import app.notesmcp.android.data.remote.dto.ItemPageDto
import app.notesmcp.android.data.remote.dto.ItemViewDto
import app.notesmcp.android.data.remote.dto.ProjectDto
import app.notesmcp.android.data.remote.dto.ProjectListDto
import app.notesmcp.android.data.remote.dto.ProjectTaskFiguresDto
import app.notesmcp.android.data.remote.dto.ProjectViewDto
import app.notesmcp.android.data.remote.dto.ProjectsWithCountsDto
import app.notesmcp.android.data.remote.dto.ReviewDto
import app.notesmcp.android.data.remote.dto.SavedViewsDto
import app.notesmcp.android.data.remote.dto.SourceListDto
import app.notesmcp.android.data.remote.dto.SourceStatsDto
import app.notesmcp.android.data.remote.dto.StatsDto
import app.notesmcp.android.data.remote.dto.TasksByProjectDto
import app.notesmcp.android.data.remote.dto.TodayExtrasDto
import app.notesmcp.android.domain.format.Markdown
import app.notesmcp.android.domain.model.ActorKind
import app.notesmcp.android.domain.model.DayCount
import app.notesmcp.android.domain.model.DiffLine
import app.notesmcp.android.domain.model.KeyScope
import app.notesmcp.android.domain.model.Priority
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.WeekNumbers
import app.notesmcp.android.domain.task.TaskGroup
import app.notesmcp.android.domain.task.TaskOrder
import app.notesmcp.android.domain.task.TaskTab
import kotlinx.serialization.DeserializationStrategy
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.add
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class ReadMapperTest {
    private fun <T> parse(fixture: String, strategy: DeserializationStrategy<T>): T =
        ApiClient.defaultJson.decodeFromString(strategy, Fixtures.load(fixture))

    @Test
    fun `an overdue task item maps status priority project and tags`() {
        val detail = parse("item_view_overdue", ItemViewDto.serializer()).toDetail()
        assertEquals(TaskStatus.OVERDUE, detail.status)
        assertEquals(5, detail.daysOverdue)
        assertEquals(Priority.URGENT, detail.priority)
        assertEquals("Payments revamp", detail.projectName)
        assertEquals(listOf("backend"), detail.tags)
        assertNotNull(detail.lastChange)
        assertTrue(detail.isTask)
    }

    @Test
    fun `a note has no status and keeps its body`() {
        val detail = parse("item_view_note", ItemViewDto.serializer()).toDetail()
        assertNull(detail.status)
        assertFalse(detail.isTask)
        assertTrue(detail.body.isNotBlank())
        assertEquals(Markdown.blocks(detail.body), detail.blocks)
    }

    @Test
    fun `a link says whether it points at a task or a note, and whether that is done`() {
        val detail = parse("item_view_note", ItemViewDto.serializer()).toDetail()
        val runbook = detail.links.single()
        assertEquals(true to false, runbook.isTask to runbook.done)
        assertEquals(false, detail.backlinks.single().isTask)
        val gone = ApiClient.defaultJson.decodeFromString(
            ItemViewDto.serializer(),
            Fixtures.load("item_view_note").replace("\"item_is_task\": true", "\"item_is_task\": null")
        ).toDetail().links.single()
        assertNull(gone.isTask)
    }

    @Test
    fun `a repeating task carries the server's phrase for its repeat`() {
        val json = Fixtures.load("item_view_overdue").trimEnd().removeSuffix("}") +
            ""","repeat": {"rule": "weeks:1", "label": "Weekly"}}"""
        val detail = ApiClient.defaultJson.decodeFromString(ItemViewDto.serializer(), json).toDetail()
        assertEquals("Weekly", detail.repeatLabel)
        assertNull(parse("item_view_overdue", ItemViewDto.serializer()).toDetail().repeatLabel)
    }

    @Test
    fun `the numbers a body quotes reach the item page only as the server named them`() {
        val json = Fixtures.load("item_view_note").trimEnd().removeSuffix("}") +
            ""","item_refs": {"#8": "01ITEM8"}, "wikilinks": {"old name": "01ITEM9"}}"""
        val detail = ApiClient.defaultJson.decodeFromString(ItemViewDto.serializer(), json).toDetail()
        assertEquals(mapOf("#8" to "01ITEM8"), detail.itemRefs)
        assertEquals(mapOf("old name" to "01ITEM9"), detail.wikiLinks)
        assertEquals(emptyMap<String, String>(), parse("item_view_note", ItemViewDto.serializer()).toDetail().itemRefs)
    }

    @Test
    fun `every recorded item view maps without error`() {
        listOf(
            "item_view_agent_created", "item_view_archived", "item_view_child", "item_view_done",
            "item_view_due_today", "item_view_fanout_blocker", "item_view_note_long", "item_view_snoozed",
            "item_view_waiting", "item_view_with_attachment"
        ).forEach { name -> parse(name, ItemViewDto.serializer()).toDetail() }
    }

    @Test
    fun `a waiting item keeps what it waits on and a blocker what it holds up`() {
        val waiting = parse("item_view_waiting", ItemViewDto.serializer()).toDetail()
        assertEquals(TaskStatus.WAITING, waiting.status)
        assertTrue(waiting.waitsOn.isNotEmpty())
        val blocker = parse("item_view_fanout_blocker", ItemViewDto.serializer()).toDetail()
        assertTrue(blocker.holdsUp.isNotEmpty())
    }

    @Test
    fun `a status the app does not know fails loudly`() {
        val broken = Fixtures.load("item_view_overdue").replace("\"status\": \"overdue\"", "\"status\": \"sideways\"")
        val dto = ApiClient.defaultJson.decodeFromString(ItemViewDto.serializer(), broken)
        try {
            dto.toDetail()
            fail("expected a SerializationException")
        } catch (e: SerializationException) {
            assertTrue(e.message.orEmpty().contains("sideways"))
        }
    }

    @Test
    fun `notes list maps a preview from the first non blank line`() {
        val notes = parse("find_items_notes_compact", ItemPageDto.serializer()).items.map { it.toNoteSummary() }
        assertTrue(notes.isNotEmpty())
        assertTrue(notes.all { it.preview.length <= 140 && !it.preview.contains('\n') })
        assertTrue(notes.all { !it.isTask })
    }

    @Test
    fun `projects drop archived ones`() {
        val all = parse("projects_list", ProjectListDto.serializer())
        assertEquals(3, all.toSummaries().size)
        val withArchived = all.copy(projects = all.projects + all.projects.first().copy(id = "x", archived = true))
        assertEquals(3, withArchived.toSummaries().size)
    }

    @Test
    fun `project view maps counts health tasks and notes`() {
        val detail = parse("project_view", ProjectViewDto.serializer()).toDetail()
        assertTrue(detail.total > 0)
        assertTrue(detail.tasks.isNotEmpty())
        assertTrue(detail.notes.isNotEmpty())
        assertTrue(detail.updates.isNotEmpty())
        assertNotNull(detail.health)
    }

    @Test
    fun `inbox and activity entries carry readable diffs`() {
        val inbox = parse("inbox_changes", ReviewDto.serializer()).toPendingChanges()
        assertTrue(inbox.count > 0)
        val first = inbox.changes.first { it.diff.isNotEmpty() }
        assertEquals("body", first.diff.first().field)
        assertNotNull(first.diff.first().from)
        assertNotNull(first.diff.first().to)
        val feed = parse("activity_feed", ActivityDto.serializer()).events.map { it.toEntry() }
        assertTrue(feed.any { it.isAgent })
    }

    @Test
    fun `a list inside a pair is joined so tags read as names`() {
        val diff = buildJsonObject {
            put(
                "tags",
                buildJsonArray {
                    add(buildJsonArray { add("old") })
                    add(
                        buildJsonArray {
                            add("old")
                            add("backend")
                        }
                    )
                }
            )
        }.toDiffLines().single()
        assertEquals("old", diff.from)
        assertEquals("old, backend", diff.to)
    }

    @Test
    fun `markdown in titles is dropped from rows and change entries`() {
        val feed = parse("activity_feed", ActivityDto.serializer())
        val event = feed.events.first().copy(itemTitle = "Watch [this](https://example.com)")
        assertEquals("Watch this", event.toEntry().itemTitle)
    }

    @Test
    fun `diff shapes other than pairs are shown as text and nulls are kept`() {
        val diff = buildJsonObject {
            put(
                "due",
                buildJsonArray {
                    add(JsonNull)
                    add("2026-11-20")
                }
            )
            put("priority", "high")
            put(
                "tags",
                buildJsonArray {
                    add("a")
                    add("b")
                    add("c")
                }
            )
        }.toDiffLines()
        assertNull(diff.first { it.field == "due" }.from)
        assertEquals("2026-11-20", diff.first { it.field == "due" }.to)
        assertEquals("high", diff.first { it.field == "priority" }.to)
        assertEquals("[\"a\",\"b\",\"c\"]", diff.first { it.field == "tags" }.to)
        assertTrue((null as kotlinx.serialization.json.JsonObject?).toDiffLines().isEmpty())
    }

    @Test
    fun `sources agents graph and insights map`() {
        assertEquals("local", parse("sources", SourceListDto.serializer()).items.first().toSummary().name)
        val agents =
            overview(
                parse("agents_connected_keys", AgentKeysDto.serializer()),
                parse("agents_rules", AgentRulesDto.serializer())
            )
        assertTrue(agents.keys.any { it.scope == KeyScope.ADMIN })
        // Each key says whether it is an AI tool or a person's app, as the server sends it.
        assertEquals(ActorKind.AGENT, agents.keys.single { it.label == "Claude agent (test)" }.kind)
        assertEquals(ActorKind.PERSON, agents.keys.single { it.label == "Android app (test)" }.kind)
        // A key limited to some projects and actions carries the server's one-line summary; others none.
        val claude = agents.keys.single { it.label == "Claude agent (test)" }
        assertEquals("Payments revamp (write) · 3 action groups", claude.reach)
        assertEquals("", agents.keys.single { it.label == "Android app (test)" }.reach)
        assertTrue(agents.rules.isNotEmpty())
        val page = parse("graph", GraphPageDto.serializer())
        val graph = GraphDto(nodes = page.items, blocks = page.blocks).toGraph()
        assertTrue(graph.nodes.isNotEmpty())
        val stats =
            insights(parse("queries_stats", StatsDto.serializer()), parse("projects_list", ProjectListDto.serializer()))
        assertTrue(stats.byProject.any { it.projectName == "Payments revamp" })
        assertTrue(stats.byProject.zipWithNext().all { (a, b) -> a.total >= b.total })
    }

    @Test
    fun `the insight tiles count tasks in every project and none, so open plus done is the total`() {
        val stats = StatsDto(
            total = 9,
            bySource = mapOf(
                "local" to SourceStatsDto(total = 7, openAll = 5, openTasks = 3, done = 2),
                "todoist" to SourceStatsDto(total = 2, openAll = 1, openTasks = 1, done = 1)
            ),
            byProject = mapOf("p1" to SourceStatsDto(total = 3, openAll = 2, openTasks = 2, done = 1))
        )
        val result = insights(stats, ProjectListDto(emptyList()))
        // Two notes are open items but not open work, as on Today and the web's Insights.
        assertEquals(7, result.total)
        assertEquals(4, result.open)
        assertEquals(3, result.done)
        assertEquals(2, result.byProject.single().open)
        assertEquals(3, result.byProject.single().total)
    }

    @Test
    fun `a search hit keeps its due time so the row can say when it is due`() {
        val hits = parse("search", ItemPageDto.serializer()).items.map { it.toNoteSummary() }
        assertEquals("2026-11-19T17:00:00+05:30", hits.first { it.title == "Load-test the ledger service" }.dueAt)
        assertEquals(null, hits.first { it.title == "Payments architecture" }.dueAt)
    }

    @Test
    fun `the map answer decodes into a graph with its blockers and sources`() {
        // The Map's nodes are compact; a field the app needs but the server leaves out failed the whole page.
        val graph = parse("map", GraphDto.serializer()).toGraph()
        assertEquals(3, graph.nodes.size)
        assertTrue(graph.nodes.all { it.source == "local" })
        assertEquals(TaskStatus.WAITING, graph.nodes.first { it.title == "Plan the sprint" }.status)
        assertEquals(2, graph.blocks.size)
    }

    @Test
    fun `a project holding only notes has no work, so insights leave it out`() {
        val stats = StatsDto(
            total = 4,
            bySource = mapOf("local" to SourceStatsDto(total = 4, openAll = 4, openTasks = 1, done = 0)),
            byProject = mapOf(
                "notes" to SourceStatsDto(total = 3, openAll = 3, openTasks = 0, done = 0),
                "work" to SourceStatsDto(total = 1, openAll = 1, openTasks = 1, done = 0)
            )
        )
        assertEquals(listOf("work"), insights(stats, ProjectListDto(emptyList())).byProject.map { it.projectId })
    }

    @Test
    fun `insights name projects by path so two sub-projects called API stay apart`() {
        fun project(id: String, name: String, parent: String? = null) =
            ProjectDto(
                id,
                name,
                parentId = parent,
                createdAt = "2026-11-01T00:00:00Z",
                updatedAt = "2026-11-01T00:00:00Z"
            )
        val list = ProjectListDto(
            listOf(project("d", "Data"), project("w", "Web"), project("a1", "API", "d"), project("a2", "API", "w"))
        )
        val counts = SourceStatsDto(total = 2, openAll = 1, openTasks = 1, done = 1)
        val stats = StatsDto(total = 4, bySource = emptyMap(), byProject = mapOf("a1" to counts, "a2" to counts))
        val rows = insights(stats, list).byProject.associateBy { it.projectId }
        assertEquals("Data › API", rows.getValue("a1").projectName)
        assertEquals("Web › API", rows.getValue("a2").projectName)
        assertTrue(rows.values.all { it.known })
    }

    @Test
    fun `insights keep a project that is missing from the list under a short id`() {
        val stats = parse("queries_stats", StatsDto.serializer())
        val result = insights(stats, ProjectListDto(emptyList()))
        assertEquals(stats.byProject.size, result.byProject.size)
        assertTrue(result.byProject.all { it.projectName.length == 6 && !it.known })
    }

    @Test
    fun `the today extras map workload week chart days recent and pinned notes`() {
        val extras = parse("today_view", TodayExtrasDto.serializer()).toExtras()
        val home = extras.byProject.first { it.project == "Home renovation" }
        assertEquals(5, home.open)
        assertEquals(3, home.waiting)
        assertEquals(1f / 6f, home.progress, 0.0001f)
        assertEquals(WeekNumbers(done = 4, doneLastWeek = 0, overdue = 3, open = 23), extras.week)
        assertEquals(listOf(DayCount("2026-11-13", created = 33, done = 4)), extras.days)
        assertEquals("Reading list", extras.recent.first().title)
        assertEquals("Payments architecture", extras.pinned.first().title)
    }

    @Test
    fun `the recorded saved views map to task queries`() {
        val views = parse("saved_views", SavedViewsDto.serializer()).toViews()
        val first = views.first { it.name == "Backend overdue" }.query
        assertEquals(TaskTab.OVERDUE, first.tab)
        assertEquals(TaskGroup.PROJECT, first.group)
        assertEquals(TaskOrder.PRIORITY, first.order)
        assertEquals("#backend", first.text)
        val second = views.first { it.name == "Home errands" }.query
        assertEquals(true, second.showDone)
        assertEquals(TaskGroup.DUE, second.group)
    }

    @Test
    fun `a record type's view is never a Tasks tab`() {
        val both = parse("saved_views", SavedViewsDto.serializer()).let { tasks ->
            tasks.copy(views = tasks.views + parse("saved_views_record", SavedViewsDto.serializer()).views)
        }
        assertEquals(listOf("Backend overdue", "Home errands"), both.toViews().map { it.name })
    }

    @Test
    fun `a list that carries tag names puts them on the note and an older server's list leaves them empty`() {
        val withNames = parse("find_items_with_tag_names", ItemPageDto.serializer()).items.map { it.toNoteSummary() }
        assertEquals(listOf("alpha", "zeta"), withNames[0].tags)
        assertEquals(emptyList<String>(), withNames[1].tags)
        val older = parse("find_items_notes_compact", ItemPageDto.serializer()).items.map { it.toNoteSummary() }
        assertTrue(older.all { it.tags.isEmpty() })
    }

    @Test
    fun `projects get their open count from by-project, zero when left out, unknown without it`() {
        val list = ProjectListDto(
            listOf(
                ProjectDto("p1", "Payments", createdAt = "2026-01-01T00:00:00Z", updatedAt = "2026-01-01T00:00:00Z"),
                ProjectDto("p2", "Ledger", createdAt = "2026-01-01T00:00:00Z", updatedAt = "2026-01-01T00:00:00Z")
            )
        )
        val counts = TasksByProjectDto(mapOf("p1" to ProjectTaskFiguresDto(open = 7)))
        assertEquals(listOf(7, 0), ProjectsWithCountsDto(list, counts).toSummaries().map { it.openTasks })
        assertEquals(listOf(null, null), ProjectsWithCountsDto(list).toSummaries().map { it.openTasks })
    }

    @Test
    fun `a project carries its next due task and how late it is, from by-project`() {
        val counts = parse("tasks_by_project", TasksByProjectDto.serializer())
        val list = ProjectListDto(
            listOf(
                ProjectDto(
                    "01M9GF0QH08PESN5HBYZHT829C",
                    "Payments",
                    createdAt = "2026-01-01T00:00:00Z",
                    updatedAt = "2026-01-01T00:00:00Z"
                ),
                ProjectDto("p2", "Empty", createdAt = "2026-01-01T00:00:00Z", updatedAt = "2026-01-01T00:00:00Z")
            )
        )
        val (payments, empty) = ProjectsWithCountsDto(list, counts).toSummaries()
        val next = checkNotNull(payments.nextDue)
        assertEquals("Reconcile failed refunds from last sprint", next.title)
        assertEquals(7, next.daysOverdue)
        assertEquals("2026-12-04T17:00:00+05:30", next.dueAt)
        assertNull(empty.nextDue)
    }

    @Test
    fun `the review list keeps agent changes only and every change says who made it`() {
        val inbox = ApiClient.defaultJson.decodeFromString(
            ReviewDto.serializer(),
            """{"total":1,"items":[""" +
                """{"id":1,"item_id":"i","op":"update","actor":"Planner","actor_kind":"agent","is_agent":true},""" +
                """{"id":2,"item_id":"i","op":"update","actor":"phone","actor_kind":"person"},""" +
                """{"id":3,"item_id":"i","op":"update","actor":"system","actor_kind":"system"},""" +
                """{"id":5,"item_id":"i","op":"sync","actor":"Todoist","actor_kind":"source"},""" +
                """{"id":4,"item_id":"i","op":"update","actor":"old"}]}"""
        ).toPendingChanges()
        assertEquals(listOf(1L, 4L), inbox.changes.map { it.id })
        assertEquals("Planner", inbox.changes.first().actor)
        assertEquals(ActorKind.AGENT, inbox.changes.first().kind)
        assertEquals(ActorKind.UNKNOWN, inbox.changes.last().kind)
        assertEquals(1, inbox.count)
    }

    @Test
    fun `a note and an item page carry pinned from the item payload and read false when it is absent`() {
        val page = ApiClient.defaultJson.decodeFromString(
            ItemPageDto.serializer(),
            Fixtures.load("find_items_notes_compact").replaceFirst("\"id\"", "\"pinned\": true, \"id\"")
        )
        val notes = page.items.map { it.toNoteSummary() }
        assertTrue(notes.first().pinned)
        assertTrue(notes.drop(1).none { it.pinned })
        val older = parse("item_view_note", ItemViewDto.serializer())
        assertFalse(older.toDetail().pinned)
        val view = Fixtures.load("item_view_note").replaceFirst("\"id\"", "\"pinned\": true, \"id\"")
        assertTrue(ApiClient.defaultJson.decodeFromString(ItemViewDto.serializer(), view).toDetail().pinned)
    }

    @Test
    fun `a kept thread says who wrote each comment and which ones this key may change`() {
        val dto = ApiClient.defaultJson.decodeFromString(
            CommentsDto.serializer(),
            Fixtures.load("item_comments_local")
        )
        val (mine, agent) = dto.toComments()
        assertEquals("01MC0MMENT0000000000000001", mine.id)
        assertTrue(mine.byYou && mine.editable && mine.edited)
        assertEquals("claude-desktop", agent.author)
        assertTrue(!agent.byYou && !agent.editable && !agent.edited)
    }

    @Test
    fun `a provider's comment has no id and is never editable`() {
        val dto = ApiClient.defaultJson.decodeFromString(
            CommentsDto.serializer(),
            """{"items":[{"author":"octo","body":"lgtm","created_at":"2026-01-01T00:00:00Z","editable":true}]}"""
        )
        val only = dto.toComments().single()
        assertNull(only.id)
        assertTrue(!only.editable && !only.byYou)
    }

    @Test
    fun `an item history row keeps its field diff, so it can say what changed`() {
        val json = """{"items": [{"op": "set_priority", "actor": "You", "at": "2026-12-16T08:23:00+00:00",
            "diff": {"priority": [null, "low"]}}, {"op": "add_comment", "actor": "You", "at": "2026-12-16T10:20:00+00:00"}]}"""
        val changes = ApiClient.defaultJson.decodeFromString(HistoryDto.serializer(), json).toChanges()
        assertEquals(listOf(DiffLine("priority", null, "low")), changes[0].diff)
        assertEquals(emptyList<DiffLine>(), changes[1].diff)
    }
}
