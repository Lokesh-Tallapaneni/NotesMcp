package app.notesmcp.android.data.repository

import app.notesmcp.android.core.dispatchers.SingleFlight
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.flatMap
import app.notesmcp.android.core.result.map
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.local.ItemDao
import app.notesmcp.android.data.local.SnapshotDao
import app.notesmcp.android.data.mapper.insights
import app.notesmcp.android.data.mapper.overview
import app.notesmcp.android.data.mapper.toAttachments
import app.notesmcp.android.data.mapper.toChanges
import app.notesmcp.android.data.mapper.toComments
import app.notesmcp.android.data.mapper.toDetail
import app.notesmcp.android.data.mapper.toEntry
import app.notesmcp.android.data.mapper.toGraph
import app.notesmcp.android.data.mapper.toNoteSummary
import app.notesmcp.android.data.mapper.toPendingChanges
import app.notesmcp.android.data.mapper.toSummaries
import app.notesmcp.android.data.mapper.toSummary
import app.notesmcp.android.data.mapper.toTaskSummary
import app.notesmcp.android.data.mapper.toViews
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.data.remote.ProjectsApi
import app.notesmcp.android.data.remote.dto.ActivityDto
import app.notesmcp.android.data.remote.dto.AgentKeysDto
import app.notesmcp.android.data.remote.dto.AgentRulesDto
import app.notesmcp.android.data.remote.dto.AttachmentsDto
import app.notesmcp.android.data.remote.dto.CommentsDto
import app.notesmcp.android.data.remote.dto.GraphDto
import app.notesmcp.android.data.remote.dto.HistoryDto
import app.notesmcp.android.data.remote.dto.InsightsRawDto
import app.notesmcp.android.data.remote.dto.ItemDto
import app.notesmcp.android.data.remote.dto.ItemPageDto
import app.notesmcp.android.data.remote.dto.ItemViewDto
import app.notesmcp.android.data.remote.dto.ProjectListDto
import app.notesmcp.android.data.remote.dto.ProjectViewDto
import app.notesmcp.android.data.remote.dto.ProjectsWithCountsDto
import app.notesmcp.android.data.remote.dto.ReviewDto
import app.notesmcp.android.data.remote.dto.SavedViewsDto
import app.notesmcp.android.data.remote.dto.SourceListDto
import app.notesmcp.android.data.remote.dto.TagListDto
import app.notesmcp.android.data.remote.dto.TaskListDto
import app.notesmcp.android.domain.model.AgentsOverview
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.domain.model.ChangeInfo
import app.notesmcp.android.domain.model.Graph
import app.notesmcp.android.domain.model.InboxTasks
import app.notesmcp.android.domain.model.Insights
import app.notesmcp.android.domain.model.ItemAttachment
import app.notesmcp.android.domain.model.ItemComment
import app.notesmcp.android.domain.model.ItemDetail
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.NotesPage
import app.notesmcp.android.domain.model.PendingChanges
import app.notesmcp.android.domain.model.ProjectDetail
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.domain.model.ReviewContent
import app.notesmcp.android.domain.model.SourceSummary
import app.notesmcp.android.domain.model.TagSummary
import app.notesmcp.android.domain.model.TodayContent
import app.notesmcp.android.domain.model.dueEntries
import app.notesmcp.android.domain.task.DatedTasks
import app.notesmcp.android.domain.task.SavedView
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.serialization.KSerializer
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/** Notes read at first: two pages of 500; each "Load more" adds a page for the rest of the session. */
private const val FIRST_NOTE_PAGES = 2
private const val FIRST_ARCHIVE_PAGES = 2

/**
 * The saved, refreshable answers behind the read-only screens. Each function returns a [Resource] for one
 * endpoint (and its arguments); screens never see DTOs.
 */
class ReadRepository(
    private val api: NotesApi,
    private val snapshots: SnapshotDao,
    private val items: ItemDao,
    private val json: Json,
    private val clock: AppClock,
    /** Where saved answers are decoded and encoded: never the main thread. */
    private val work: CoroutineDispatcher,
    private val projectsApi: ProjectsApi
) {
    private fun <R, D> resource(
        key: String,
        serializer: KSerializer<R>,
        fetch: suspend () -> AppResult<R>,
        toDomain: (R) -> D
    ): Resource<D> = DispatchedResource(CachedResource(key, serializer, snapshots, json, clock, fetch, toDomain), work)

    /** One thing by id: its saved copy is dropped when the server says it no longer exists. */
    private fun <R, D> oneThing(
        key: String,
        serializer: KSerializer<R>,
        fetch: suspend () -> AppResult<R>,
        toDomain: (R) -> D
    ): Resource<D> = DispatchedResource(
        CachedResource(key, serializer, snapshots, json, clock, fetch, toDomain, forgetWhenGone = true),
        work
    )

    fun item(id: String): Resource<ItemDetail> =
        oneThing("item:$id", ItemViewDto.serializer(), { api.itemView(id) }, ItemViewDto::toDetail)

    /** The workload table, chart, week numbers and recent edits that sit under the Today lists. */
    /** The Tasks views saved on the server, so the phone shows the same ones as the web. */
    fun savedViews(): Resource<List<SavedView>> =
        resource("saved-views", SavedViewsDto.serializer(), { api.savedViews() }, SavedViewsDto::toViews)

    fun itemHistory(id: String): Resource<List<ChangeInfo>> =
        resource("history:$id", HistoryDto.serializer(), { api.itemHistory(id) }, HistoryDto::toChanges)

    fun itemAttachments(id: String): Resource<List<ItemAttachment>> =
        resource("attachments:$id", AttachmentsDto.serializer(), {
            api.itemAttachments(id)
        }, AttachmentsDto::toAttachments)

    fun itemComments(id: String): Resource<List<ItemComment>> =
        resource("comments:$id", CommentsDto.serializer(), { api.itemComments(id) }, CommentsDto::toComments)

    /** Notes (pinned ones marked by the server) for the Notes screen, with how many the server holds in all. */
    fun notesWithTotal(): Resource<NotesPage> = notesPage()

    private var notePages = FIRST_NOTE_PAGES
    private val notesFlight = SingleFlight<AppResult<Unit>>()

    /** Reads one more page of notes and keeps it on later refreshes this session. */
    suspend fun loadMoreNotes(): AppResult<Unit> {
        notesFlight.exclusive { notePages++ }
        return notes().refresh()
    }

    private fun fetchNotes() = suspend { collectPages(notePages, { api.notes(it) }) }

    /** Notes, newest first, as many pages as this session has asked for (1,000 at first). */
    fun notes(): Resource<List<NoteSummary>> = OneAtATime(
        resource("notes", ItemPageDto.serializer(), fetchNotes()) { page -> page.items.map { it.toNoteSummary() } },
        notesFlight
    )

    /** The same saved answer as [notes], with the server's total and whether more can be read. */
    private fun notesPage(): Resource<NotesPage> = OneAtATime(
        resource("notes", ItemPageDto.serializer(), fetchNotes()) { page ->
            NotesPage(page.items.map { it.toNoteSummary() }, page.total, more = page.nextCursor != null)
        },
        notesFlight
    )

    private var archivePages = FIRST_ARCHIVE_PAGES
    private val archiveFlight = SingleFlight<AppResult<Unit>>()

    /** Reads one more page of the archive and keeps it on later refreshes this session. */
    suspend fun loadMoreArchive(): AppResult<Unit> {
        archiveFlight.exclusive { archivePages++ }
        return archive().refresh()
    }

    /**
     * Archived items, newest first, as many pages as this session has asked for; an older server's active items are
     * dropped. The page says how many are archived in all and whether more can be read, as Notes does.
     */
    fun archive(): Resource<NotesPage> = OneAtATime(
        resource("archive", ItemPageDto.serializer(), {
            collectPages(archivePages, { api.archived(it) }) { it.archived }
        }) { page -> NotesPage(page.items.map { it.toNoteSummary() }, page.total, more = page.nextCursor != null) },
        archiveFlight
    )

    fun projects(): Resource<List<ProjectSummary>> =
        resource("projects", ProjectListDto.serializer(), { api.projects() }, ProjectListDto::toSummaries)

    /** After a project write: the plain list (pickers) and the one with counts (Projects screen). */
    suspend fun refreshProjects() {
        projects().refresh()
        projectsWithCounts().refresh()
        archivedProjects().refresh()
    }

    /** Archived projects, newest list from the server, for the Projects screen's Archived section. */
    fun archivedProjects(): Resource<List<ProjectSummary>> =
        resource("projects-archived", ProjectListDto.serializer(), { projectsApi.withArchived() }) { list ->
            list.projects.filter { it.archived }.map { ProjectSummary(it.id, it.name, true, it.parentId) }
                .sortedBy { it.name.lowercase(java.util.Locale.ROOT) }
        }

    /** Projects with each one's open-task count; a server without `tasks/by-project` gives the list alone. */
    fun projectsWithCounts(): Resource<List<ProjectSummary>> = resource(
        "projects-counts",
        ProjectsWithCountsDto.serializer(),
        {
            api.projects().flatMap { list ->
                when (val counts = api.tasksByProject()) {
                    is AppResult.Success -> AppResult.Success(ProjectsWithCountsDto(list, counts.value))
                    is AppResult.Failure ->
                        if (counts.error ==
                            AppError.RouteMissing
                        ) {
                            AppResult.Success(ProjectsWithCountsDto(list))
                        } else {
                            counts
                        }
                }
            }
        },
        ProjectsWithCountsDto::toSummaries
    )

    fun project(id: String): Resource<ProjectDetail> =
        oneThing("project:$id", ProjectViewDto.serializer(), { api.projectView(id) }, ProjectViewDto::toDetail)

    fun tags(): Resource<List<TagSummary>> =
        resource("tags", TagListDto.serializer(), { api.tags() }) { it.tags.map { tag -> tag.toSummary() } }

    fun sources(): Resource<List<SourceSummary>> =
        resource("sources", SourceListDto.serializer(), { api.sources() }) { it.items.map { s -> s.toSummary() } }

    fun pendingChanges(): Resource<PendingChanges> = resource("review", ReviewDto.serializer(), {
        api.pendingChanges()
    }, ReviewDto::toPendingChanges)

    fun activity(): Resource<List<ChangeEntry>> =
        resource("activity", ActivityDto.serializer(), { api.activity() }) { it.events.map { e -> e.toEntry() } }

    fun agents(): Resource<AgentsOverview> = resource(
        "agents",
        AgentsRaw.serializer(),
        {
            api.agents.keys().flatMap { keys ->
                api.agents.rules().map { rules -> AgentsRaw(keys, rules) }
            }
        }
    ) { overview(it.keys, it.rules) }

    /** Upcoming's tasks: the server's overdue ones and those due today or later, however many undated tasks exist. */
    fun datedTasks(): Resource<DatedTasks> = resource(
        "upcoming",
        DatedTasksRaw.serializer(),
        {
            api.tasks(tab = "overdue", limit = NotesApi.UPCOMING_PAGE).flatMap { overdue ->
                api.tasks(tab = "upcoming", limit = NotesApi.UPCOMING_PAGE).map { coming ->
                    DatedTasksRaw(overdue, coming)
                }
            }
        }
    ) { raw ->
        DatedTasks(
            (raw.overdue.tasks + raw.coming.tasks).map { it.toTaskSummary() },
            overdueMore = raw.overdue.nextCursor != null
        )
    }

    fun graph(): Resource<Graph> = resource("graph", GraphDto.serializer(), { api.wholeGraph() }, GraphDto::toGraph)

    fun insights(): Resource<Insights> = resource(
        "insights",
        InsightsRawDto.serializer(),
        { api.stats().flatMap { stats -> api.projects().map { InsightsRawDto(stats, it) } } }
    ) { insights(it.stats, it.projects) }

    /** Agent changes, unhealthy sources and today's due tasks as one list (spec 9.2). */
    private var inboxPages = 1
    private val inboxFlight = SingleFlight<AppResult<Unit>>()

    /** The Inbox's tasks (no project, no date), as many pages as this session has asked for. */
    fun inboxTasks(): Resource<InboxTasks> = OneAtATime(
        resource("inbox-tasks", TaskListDto.serializer(), {
            collectTaskPages(inboxPages) { api.tasks(cursor = it, limit = NotesApi.INBOX_TASK_PAGE, tab = "inbox") }
        }) { page ->
            InboxTasks(
                page.tasks.map { it.toTaskSummary() },
                page.total ?: page.tasks.size,
                more =
                page.nextCursor != null
            )
        },
        inboxFlight
    )

    /** Reads one more page of the Inbox and keeps it on later refreshes this session. */
    suspend fun loadMoreInbox(): AppResult<Unit> {
        inboxFlight.exclusive { inboxPages++ }
        return inboxTasks().refresh()
    }

    /** Review: agent changes, sources needing attention, and due or woken tasks. */
    fun reviewContent(today: Resource<TodayContent>): Resource<ReviewContent> =
        combineResources(pendingChanges(), sources(), today) { pending, sources, todayContent ->
            ReviewContent(
                changes = pending.changes,
                sources = sources.filter { it.needsAttention },
                due = dueEntries(todayContent.actNow, todayContent.backFromSnooze),
                changesWaiting = maxOf(pending.count, pending.changes.size)
            )
        }
}

/** Upcoming's two task pages saved together. */
@Serializable
data class DatedTasksRaw(val overdue: TaskListDto, val coming: TaskListDto)

/** The agent answers saved together; [sessions] is null for a key that may not manage running agents. */
@Serializable
data class AgentsRaw(val keys: AgentKeysDto, val rules: AgentRulesDto)

/**
 * Follows the server's cursor for up to [maxPages] pages and keeps the items [keep] accepts. Reaching the limit with
 * more to read marks the result truncated.
 */
/** Up to [maxPages] task pages joined, keeping the first page's total and the last page's cursor. */
internal suspend fun collectTaskPages(
    maxPages: Int,
    fetch: suspend (cursor: String?) -> AppResult<TaskListDto>
): AppResult<TaskListDto> {
    var joined = when (val first = fetch(null)) {
        is AppResult.Failure -> return first
        is AppResult.Success -> first.value
    }
    repeat(maxPages - 1) {
        val cursor = joined.nextCursor ?: return AppResult.Success(joined)
        when (val result = fetch(cursor)) {
            is AppResult.Failure -> return result
            is AppResult.Success -> joined = joined.copy(
                tasks = (joined.tasks + result.value.tasks).distinctBy { it.id },
                nextCursor = result.value.nextCursor
            )
        }
    }
    return AppResult.Success(joined)
}

internal suspend fun collectPages(
    maxPages: Int,
    fetch: suspend (cursor: String?) -> AppResult<ItemPageDto>,
    keep: (ItemDto) -> Boolean = { true }
): AppResult<ItemPageDto> {
    var cursor: String? = null
    var total: Int? = null
    val items = mutableListOf<ItemDto>()
    repeat(maxPages) {
        when (val result = fetch(cursor)) {
            is AppResult.Failure -> return result
            is AppResult.Success -> {
                items += result.value.items.filter(keep)
                total = total ?: result.value.total
                cursor = result.value.nextCursor
            }
        }
        if (cursor == null) return AppResult.Success(ItemPageDto(items.distinctBy { it.id }, total = total))
    }
    return AppResult.Success(ItemPageDto(items.distinctBy { it.id }, total = total, nextCursor = cursor))
}
