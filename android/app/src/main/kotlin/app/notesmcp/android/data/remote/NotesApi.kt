package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.flatMap
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.dto.ActivityDto
import app.notesmcp.android.data.remote.dto.AgentKeysDto
import app.notesmcp.android.data.remote.dto.AgentRulesDto
import app.notesmcp.android.data.remote.dto.ApiHealthDto
import app.notesmcp.android.data.remote.dto.AttachmentUploadDto
import app.notesmcp.android.data.remote.dto.AttachmentsDto
import app.notesmcp.android.data.remote.dto.BodyTaskRequestDto
import app.notesmcp.android.data.remote.dto.ClearableField
import app.notesmcp.android.data.remote.dto.CommentRequestDto
import app.notesmcp.android.data.remote.dto.CommentsDto
import app.notesmcp.android.data.remote.dto.ConnectedKeysDto
import app.notesmcp.android.data.remote.dto.CreateItemRequestDto
import app.notesmcp.android.data.remote.dto.CreateProjectRequestDto
import app.notesmcp.android.data.remote.dto.DueRequestDto
import app.notesmcp.android.data.remote.dto.GraphDto
import app.notesmcp.android.data.remote.dto.GraphPageDto
import app.notesmcp.android.data.remote.dto.HealthDto
import app.notesmcp.android.data.remote.dto.HistoryDto
import app.notesmcp.android.data.remote.dto.InboxDto
import app.notesmcp.android.data.remote.dto.ItemDto
import app.notesmcp.android.data.remote.dto.ItemPageDto
import app.notesmcp.android.data.remote.dto.ItemPatchDto
import app.notesmcp.android.data.remote.dto.ItemViewDto
import app.notesmcp.android.data.remote.dto.NavCountsDto
import app.notesmcp.android.data.remote.dto.PaletteDto
import app.notesmcp.android.data.remote.dto.ProjectDto
import app.notesmcp.android.data.remote.dto.ProjectListDto
import app.notesmcp.android.data.remote.dto.ProjectViewDto
import app.notesmcp.android.data.remote.dto.RuleRequestDto
import app.notesmcp.android.data.remote.dto.SavedViewsDto
import app.notesmcp.android.data.remote.dto.SourceListDto
import app.notesmcp.android.data.remote.dto.StatsDto
import app.notesmcp.android.data.remote.dto.SyncRequestDto
import app.notesmcp.android.data.remote.dto.SyncResultDto
import app.notesmcp.android.data.remote.dto.SyncResultsDto
import app.notesmcp.android.data.remote.dto.TASKS_SCOPE
import app.notesmcp.android.data.remote.dto.TagListDto
import app.notesmcp.android.data.remote.dto.TagNameRequestDto
import app.notesmcp.android.data.remote.dto.TaskListDto
import app.notesmcp.android.data.remote.dto.TasksByProjectDto
import app.notesmcp.android.data.remote.dto.TodayAnswer
import app.notesmcp.android.data.remote.dto.TodayAnswerReader
import app.notesmcp.android.data.remote.dto.WhoamiDto
import kotlinx.serialization.SerializationStrategy
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** The server's read calls, one function per endpoint. Paths come from [Endpoints]. */
class NotesApi(private val client: ApiClient) {
    suspend fun health(): AppResult<HealthDto> =
        client.get(Endpoints.HEALTH, strategy = HealthDto.serializer(), authenticated = false)

    suspend fun apiHealth(): AppResult<ApiHealthDto> =
        client.get(Endpoints.API_HEALTH, strategy = ApiHealthDto.serializer())

    suspend fun connectedKeys(): AppResult<ConnectedKeysDto> =
        client.get(Endpoints.AGENT_CONNECTED_KEYS, strategy = ConnectedKeysDto.serializer())

    suspend fun whoami(): AppResult<WhoamiDto> =
        client.get(Endpoints.AGENT_WHOAMI, strategy = WhoamiDto.serializer())

    suspend fun navCounts(): AppResult<NavCountsDto> =
        client.get(Endpoints.NAV_COUNTS, strategy = NavCountsDto.serializer())

    /** Today's lists and the extras beside them, from one request. */
    suspend fun today(): AppResult<TodayAnswer> = client.get(Endpoints.TODAY, strategy = TodayAnswerReader)

    /**
     * One page of the task list; [cursor] is the previous page's next_cursor, asked with the same filters. [tab] keeps
     * one Tasks tab, chosen by the server ("overdue", "today", "waiting", "nodue", or "upcoming": due today or later).
     */
    suspend fun tasks(
        includeDone: Boolean = false,
        cursor: String? = null,
        limit: Int = TASK_PAGE,
        q: String? = null,
        tab: String? = null,
        assignee: String? = null
    ): AppResult<TaskListDto> =
        client.get(
            Endpoints.TASKS,
            buildMap {
                put("include_done", includeDone.toString())
                cursor?.let { put("cursor", it) }
                if (limit != TASK_PAGE) put("limit", limit.toString())
                q?.let { put("q", it) }
                tab?.let { put("tab", it) }
                assignee?.let { put("assignee", it) }
            },
            TaskListDto.serializer()
        )

    suspend fun findItems(
        cursor: String? = null,
        limit: Int = PAGE_SIZE,
        isTask: Boolean? = null
    ): AppResult<ItemPageDto> {
        val query = buildMap {
            put("limit", limit.toString())
            cursor?.let { put("cursor", it) }
            isTask?.let { put("is_task", it.toString()) }
        }
        return client.get(Endpoints.FIND_ITEMS, query, ItemPageDto.serializer())
    }

    /** Every project: the server answers in pages, so keep asking while it names a next cursor. */
    suspend fun projects(): AppResult<ProjectListDto> = readAllPages(
        fetch = { cursor ->
            client.get(Endpoints.PROJECTS, pageQuery(LIST_PAGE, cursor), ProjectListDto.serializer())
        },
        nextCursor = { it.nextCursor },
        join = { all, page ->
            all.copy(projects = (all.projects + page.projects).distinctBy { it.id }, nextCursor = page.nextCursor)
        }
    )

    suspend fun tags(): AppResult<TagListDto> = readAllPages(
        fetch = { cursor -> client.get(Endpoints.TAGS, pageQuery(LIST_PAGE, cursor), TagListDto.serializer()) },
        nextCursor = { it.nextCursor },
        join = { all, page ->
            all.copy(tags = (all.tags + page.tags).distinctBy { it.name }, nextCursor = page.nextCursor)
        }
    )

    /** The whole graph for the saved Tree: every page of `GET /graph`, nodes and edges joined. */
    suspend fun wholeGraph(): AppResult<GraphDto> = readAllPages(
        fetch = { cursor ->
            client.get(Endpoints.GRAPH, pageQuery(GRAPH_PAGE, cursor), GraphPageDto.serializer())
        },
        nextCursor = { it.nextCursor },
        join = { all, page ->
            all.copy(
                items = (all.items + page.items).distinctBy { it.id },
                blocks = all.blocks + page.blocks,
                nextCursor = page.nextCursor
            )
        }
    ).map { GraphDto(nodes = it.items, blocks = it.blocks.distinct()) }

    suspend fun sources(): AppResult<SourceListDto> =
        client.get(Endpoints.SOURCES, strategy = SourceListDto.serializer())

    suspend fun itemView(id: String): AppResult<ItemViewDto> =
        client.get(Endpoints.itemView(id), strategy = ItemViewDto.serializer())

    suspend fun itemHistory(id: String): AppResult<HistoryDto> =
        client.get(Endpoints.itemHistory(id), mapOf("limit" to "50"), HistoryDto.serializer())

    suspend fun itemComments(id: String): AppResult<CommentsDto> =
        client.get(Endpoints.itemComments(id), mapOf("limit" to PAGE_SIZE.toString()), CommentsDto.serializer())

    suspend fun itemAttachments(id: String): AppResult<AttachmentsDto> =
        client.get(Endpoints.itemAttachments(id), strategy = AttachmentsDto.serializer())

    /** One page of notes, newest first; the first page also asks for the total (servers that count it). */
    suspend fun notes(cursor: String? = null): AppResult<ItemPageDto> {
        val query = buildMap {
            put("is_task", "false")
            put("compact", "true")
            put("order_by", "updated")
            put("order", "desc")
            put("limit", NOTES_LIST_PAGE.toString())
            firstWithTotal(cursor)
        }
        return client.get(Endpoints.FIND_ITEMS, query, ItemPageDto.serializer())
    }

    /** A page of archived items (the first with the total "Empty archive" names); the caller drops unarchived ones. */
    suspend fun archived(cursor: String? = null): AppResult<ItemPageDto> {
        val query = buildMap {
            put("include_archived", "true")
            put("archived_only", "true")
            put("compact", "true")
            put("order_by", "updated")
            put("order", "desc")
            put("limit", ARCHIVE_PAGE.toString())
            firstWithTotal(cursor)
        }
        return client.get(Endpoints.FIND_ITEMS, query, ItemPageDto.serializer())
    }

    suspend fun tasksByProject(): AppResult<TasksByProjectDto> =
        client.get(Endpoints.TASKS_BY_PROJECT, strategy = TasksByProjectDto.serializer())

    suspend fun projectView(id: String): AppResult<ProjectViewDto> =
        client.get(Endpoints.projectView(id), strategy = ProjectViewDto.serializer())

    suspend fun inbox(): AppResult<InboxDto> =
        client.get(Endpoints.INBOX_CHANGES, mapOf("limit" to INBOX_PAGE.toString()), InboxDto.serializer())

    suspend fun activity(): AppResult<ActivityDto> =
        client.get(Endpoints.ACTIVITY_FEED, mapOf("limit" to "50", "days" to "30"), ActivityDto.serializer())

    suspend fun stats(): AppResult<StatsDto> =
        client.get(Endpoints.STATS, mapOf("days" to "14"), StatsDto.serializer())

    suspend fun agentKeys(): AppResult<AgentKeysDto> =
        client.get(Endpoints.AGENT_CONNECTED_KEYS, strategy = AgentKeysDto.serializer())

    suspend fun agentRules(): AppResult<AgentRulesDto> =
        client.get(Endpoints.AGENT_RULES, strategy = AgentRulesDto.serializer())

    suspend fun search(text: String): AppResult<ItemPageDto> = client.get(
        Endpoints.FIND_ITEMS,
        mapOf("q" to text, "compact" to "true", "limit" to SEARCH_PAGE.toString()),
        ItemPageDto.serializer()
    )

    suspend fun palette(text: String): AppResult<PaletteDto> =
        client.get(Endpoints.PALETTE, mapOf("q" to text), PaletteDto.serializer())

    suspend fun createItem(request: CreateItemRequestDto): AppResult<ItemDto> = client.post(
        Endpoints.ITEMS,
        ApiClient.defaultJson.encodeToString(CreateItemRequestDto.serializer(), request),
        strategy = ItemDto.serializer()
    )

    suspend fun setDue(itemId: String, due: String): AppResult<ItemDto> = client.patch(
        Endpoints.item(itemId),
        ApiClient.defaultJson.encodeToString(DueRequestDto.serializer(), DueRequestDto(due)),
        ItemDto.serializer()
    )

    /** A null [rule] stops the item repeating. */
    suspend fun setRepeat(itemId: String, rule: String?): AppResult<Unit> =
        editItem(
            itemId,
            rule?.let { ItemPatchDto(repeat = it) } ?: ItemPatchDto(clear = setOf(ClearableField.REPEAT))
        )

    /** A null [day] takes the item off the plan. */
    suspend fun setPlan(itemId: String, day: String?, evening: Boolean): AppResult<Unit> = editItem(
        itemId,
        day?.let { ItemPatchDto(plan = it, planEvening = true.takeIf { evening }) }
            ?: ItemPatchDto(clear = setOf(ClearableField.PLAN))
    )

    /** A null [level] clears the priority. */
    suspend fun setPriority(itemId: String, level: String?): AppResult<Unit> =
        editItem(
            itemId,
            level?.let { ItemPatchDto(priority = it) } ?: ItemPatchDto(clear = setOf(ClearableField.PRIORITY))
        )

    suspend fun createProject(name: String, idempotencyKey: String, parentId: String? = null): AppResult<ProjectDto> =
        client.post(
            Endpoints.PROJECTS,
            ApiClient.defaultJson.encodeToString(
                CreateProjectRequestDto.serializer(),
                CreateProjectRequestDto(name, parentId, idempotencyKey)
            ),
            strategy = ProjectDto.serializer()
        )

    suspend fun createTag(name: String): AppResult<Unit> =
        postJson(Endpoints.TAGS, TagNameRequestDto.serializer(), TagNameRequestDto(name))

    // The answers to these calls are not read, only whether the server accepted them, so any JSON body is fine.
    // Completing, reopening, snoozing, waking, archiving and restoring are fields of the one item edit.
    suspend fun markDone(itemId: String, force: Boolean): AppResult<Unit> =
        editItem(itemId, ItemPatchDto(done = true, force = true.takeIf { force }))

    suspend fun reopen(itemId: String): AppResult<Unit> = editItem(itemId, ItemPatchDto(done = false))

    suspend fun snooze(itemId: String, until: String): AppResult<Unit> =
        editItem(itemId, ItemPatchDto(snoozedUntil = until))

    suspend fun unsnooze(itemId: String): AppResult<Unit> =
        editItem(itemId, ItemPatchDto(clear = setOf(ClearableField.SNOOZE)))

    suspend fun archive(itemId: String): AppResult<Unit> = editItem(itemId, ItemPatchDto(archived = true))

    suspend fun restore(itemId: String): AppResult<Unit> = editItem(itemId, ItemPatchDto(archived = false))

    suspend fun pin(itemId: String): AppResult<Unit> = editItem(itemId, ItemPatchDto(pinned = true))

    suspend fun unpin(itemId: String): AppResult<Unit> = editItem(itemId, ItemPatchDto(pinned = false))

    suspend fun editItem(itemId: String, patch: ItemPatchDto): AppResult<Unit> = client.patch(
        Endpoints.item(itemId),
        patch.encode(ApiClient.defaultJson),
        JsonElement.serializer()
    ).map { }

    suspend fun tickBodyTask(itemId: String, line: Int, checked: Boolean): AppResult<Unit> = postJson(
        Endpoints.itemBodyTask(itemId),
        BodyTaskRequestDto.serializer(),
        BodyTaskRequestDto(line, checked)
    )

    suspend fun uploadAttachment(
        itemId: String,
        fileName: String,
        contentBase64: String,
        idempotencyKey: String
    ): AppResult<Unit> = postJson(
        Endpoints.itemAttachments(itemId),
        AttachmentUploadDto.serializer(),
        AttachmentUploadDto(fileName, contentBase64, idempotencyKey)
    )

    suspend fun deleteAttachment(id: String): AppResult<Unit> =
        client.delete(Endpoints.attachment(id), strategy = JsonElement.serializer()).map { }

    suspend fun addComment(itemId: String, body: String, idempotencyKey: String): AppResult<Unit> = postJson(
        Endpoints.itemComments(itemId),
        CommentRequestDto.serializer(),
        CommentRequestDto(body, idempotencyKey)
    )

    suspend fun acceptChange(changeId: Long): AppResult<Unit> = action(Endpoints.inboxAccept(changeId))

    suspend fun revertChange(changeId: Long): AppResult<Unit> = action(Endpoints.inboxRevert(changeId))

    suspend fun acceptAllChanges(): AppResult<Unit> = action(Endpoints.INBOX_ACCEPT_ALL)

    suspend fun savedViews(): AppResult<SavedViewsDto> =
        client.get(Endpoints.SAVED_VIEWS, mapOf("scope" to TASKS_SCOPE), SavedViewsDto.serializer())

    /** [state] values are strings except the two switches, which the server stores as booleans. */
    suspend fun createSavedView(name: String, state: Map<String, String>, idempotencyKey: String): AppResult<Unit> =
        client.post(
            Endpoints.SAVED_VIEWS,
            savedViewBody(name, state, idempotencyKey),
            strategy = JsonElement.serializer()
        ).map { }

    suspend fun deleteSavedView(id: String): AppResult<Unit> =
        client.delete(Endpoints.savedView(id), strategy = JsonElement.serializer()).map { }

    /** Links between items and the edges that make one item wait on another. */
    val relations: RelationsApi = RelationsApi(client)

    val comments: CommentsApi = CommentsApi(client)

    val bulk: BulkApi = BulkApi(client)

    val tagEdits: TagsApi = TagsApi(client, ::tags)

    suspend fun setRule(rule: String, enabled: Boolean): AppResult<Unit> =
        postJson(Endpoints.AGENT_RULES, RuleRequestDto.serializer(), RuleRequestDto(rule, enabled))

    suspend fun syncSource(name: String): AppResult<SyncResultDto> =
        sync(SyncRequestDto(name)).flatMap { answer ->
            answer.results[name]?.let { AppResult.Success(it) }
                ?: AppResult.Failure(AppError.BadResponse("the sync answer has no result for $name"))
        }

    suspend fun deleteArchived(ids: List<String>): AppResult<Unit> =
        client.delete(Endpoints.ARCHIVE_ITEMS, ids.map { "ids" to it }, JsonElement.serializer()).map { }

    suspend fun emptyArchive(): AppResult<Unit> =
        client.delete(Endpoints.ARCHIVE, listOf("confirm" to "EMPTY ARCHIVE"), JsonElement.serializer()).map { }

    suspend fun syncAllSources(): AppResult<Unit> = sync(SyncRequestDto()).map { }

    private suspend fun sync(request: SyncRequestDto): AppResult<SyncResultsDto> = client.post(
        Endpoints.SYNC_SOURCES,
        ApiClient.defaultJson.encodeToString(SyncRequestDto.serializer(), request),
        strategy = SyncResultsDto.serializer()
    )

    private suspend fun action(path: String): AppResult<Unit> =
        client.post(path, strategy = JsonElement.serializer()).map { }

    private suspend fun <B> postJson(path: String, serializer: SerializationStrategy<B>, body: B): AppResult<Unit> =
        client.post(
            path,
            ApiClient.defaultJson.encodeToString(serializer, body),
            strategy = JsonElement.serializer()
        ).map { }

    /** Items created since [createdAfter] (the server's ISO text), compact, to look for one that may already exist. */
    suspend fun createdAfter(createdAfter: String): AppResult<ItemPageDto> = client.get(
        Endpoints.FIND_ITEMS,
        mapOf("created_after" to createdAfter, "compact" to "true", "limit" to NOTES_PAGE.toString()),
        ItemPageDto.serializer()
    )

    companion object {
        const val PAGE_SIZE = 50
        const val NOTES_PAGE = 100

        /** The server's largest find-items page, for the Notes list. */
        const val NOTES_LIST_PAGE = 500

        /** The server's largest task page. */
        const val TASK_PAGE = 2000

        /** Overdue and coming tasks read for Upcoming, each; the web's Upcoming reads as many. */
        const val UPCOMING_PAGE = 500
        const val SEARCH_PAGE = 50
        const val ARCHIVE_PAGE = 500

        /** Inbox tasks read per page, as the web's Inbox pages them. */
        const val INBOX_TASK_PAGE = 100

        /** The most changes the server returns in one answer; Review asks for all of them. */
        const val INBOX_PAGE = 500
        private const val LIST_PAGE = 500

        /** The server's page cap for `GET /graph`. */
        private const val GRAPH_PAGE = 2000
    }
}

private val SWITCH_KEYS = setOf("showDone", "mine")

/** The request body for a new saved view; the server refuses a switch sent as text. */
internal fun savedViewBody(name: String, state: Map<String, String>, idempotencyKey: String): String = buildJsonObject {
    put("scope", TASKS_SCOPE)
    put("name", name)
    put("idempotency_key", idempotencyKey)
    put(
        "state",
        buildJsonObject {
            state.forEach { (key, value) ->
                if (key in SWITCH_KEYS) put(key, value == "true") else put(key, value)
            }
        }
    )
}.toString()

/** The first page asks for the total; a later one names the cursor it continues from. */
private fun MutableMap<String, String>.firstWithTotal(cursor: String?) {
    if (cursor == null) put("with_total", "true") else put("cursor", cursor)
}
