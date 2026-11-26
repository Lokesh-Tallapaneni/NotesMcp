package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.dto.ActivityDto
import app.notesmcp.android.data.remote.dto.AgentKeysDto
import app.notesmcp.android.data.remote.dto.AgentRulesDto
import app.notesmcp.android.data.remote.dto.ApiHealthDto
import app.notesmcp.android.data.remote.dto.AttachmentUploadDto
import app.notesmcp.android.data.remote.dto.AttachmentsDto
import app.notesmcp.android.data.remote.dto.BodyTaskRequestDto
import app.notesmcp.android.data.remote.dto.ChangedDto
import app.notesmcp.android.data.remote.dto.CommentRequestDto
import app.notesmcp.android.data.remote.dto.CommentsDto
import app.notesmcp.android.data.remote.dto.ConnectedKeysDto
import app.notesmcp.android.data.remote.dto.CreateItemRequestDto
import app.notesmcp.android.data.remote.dto.CreateProjectRequestDto
import app.notesmcp.android.data.remote.dto.CreateTagRequestDto
import app.notesmcp.android.data.remote.dto.DeleteForeverRequestDto
import app.notesmcp.android.data.remote.dto.DependencyRequestDto
import app.notesmcp.android.data.remote.dto.DoneRequestDto
import app.notesmcp.android.data.remote.dto.DueRequestDto
import app.notesmcp.android.data.remote.dto.EmptyArchiveRequestDto
import app.notesmcp.android.data.remote.dto.GraphDto
import app.notesmcp.android.data.remote.dto.HealthDto
import app.notesmcp.android.data.remote.dto.HistoryDto
import app.notesmcp.android.data.remote.dto.InboxDto
import app.notesmcp.android.data.remote.dto.ItemDto
import app.notesmcp.android.data.remote.dto.ItemPageDto
import app.notesmcp.android.data.remote.dto.ItemPatchDto
import app.notesmcp.android.data.remote.dto.ItemViewDto
import app.notesmcp.android.data.remote.dto.LinkRequestDto
import app.notesmcp.android.data.remote.dto.ManageTagRequestDto
import app.notesmcp.android.data.remote.dto.NavCountsDto
import app.notesmcp.android.data.remote.dto.PaletteDto
import app.notesmcp.android.data.remote.dto.PinsDto
import app.notesmcp.android.data.remote.dto.PlanRequestDto
import app.notesmcp.android.data.remote.dto.PriorityRequestDto
import app.notesmcp.android.data.remote.dto.PriorityResultDto
import app.notesmcp.android.data.remote.dto.ProjectDto
import app.notesmcp.android.data.remote.dto.ProjectListDto
import app.notesmcp.android.data.remote.dto.ProjectViewDto
import app.notesmcp.android.data.remote.dto.RepeatRequestDto
import app.notesmcp.android.data.remote.dto.RuleRequestDto
import app.notesmcp.android.data.remote.dto.SavedViewsDto
import app.notesmcp.android.data.remote.dto.SnoozeRequestDto
import app.notesmcp.android.data.remote.dto.SourceListDto
import app.notesmcp.android.data.remote.dto.SourceNameRequestDto
import app.notesmcp.android.data.remote.dto.StatsDto
import app.notesmcp.android.data.remote.dto.SyncResultDto
import app.notesmcp.android.data.remote.dto.TagCreatedDto
import app.notesmcp.android.data.remote.dto.TagListDto
import app.notesmcp.android.data.remote.dto.TaskListDto
import app.notesmcp.android.data.remote.dto.TasksByProjectDto
import app.notesmcp.android.data.remote.dto.TodayAnswer
import app.notesmcp.android.data.remote.dto.TodayAnswerReader
import app.notesmcp.android.data.remote.dto.WhoamiDto
import app.notesmcp.android.domain.edit.DEFAULT_LINK_TYPE
import kotlinx.serialization.SerializationStrategy
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** The server's read calls, one function per endpoint. Paths are relative to the API prefix. */
class NotesApi(private val client: ApiClient) {
    suspend fun health(): AppResult<HealthDto> =
        client.get("health", strategy = HealthDto.serializer(), authenticated = false)

    suspend fun apiHealth(): AppResult<ApiHealthDto> =
        client.get("api/v1/health", strategy = ApiHealthDto.serializer())

    suspend fun connectedKeys(): AppResult<ConnectedKeysDto> =
        client.get("api/v1/agents/connected-keys", strategy = ConnectedKeysDto.serializer())

    suspend fun whoami(): AppResult<WhoamiDto> =
        client.get("api/v1/agents/whoami", strategy = WhoamiDto.serializer())

    suspend fun navCounts(): AppResult<NavCountsDto> =
        client.get("api/v1/nav/counts", strategy = NavCountsDto.serializer())

    /** Today's lists and the extras beside them, from one request. */
    suspend fun today(): AppResult<TodayAnswer> = client.get("api/v1/today/view", strategy = TodayAnswerReader)

    /** One page of the task list; a server without paging ignores [offset] and [limit] and sends its first 2,000. */
    suspend fun tasks(
        includeDone: Boolean = false,
        offset: Int = 0,
        limit: Int = TASK_PAGE,
        q: String? = null
    ): AppResult<TaskListDto> =
        client.get(
            "api/v1/tasks/view",
            buildMap {
                put("include_done", includeDone.toString())
                if (offset > 0) put("offset", offset.toString())
                if (limit != TASK_PAGE) put("limit", limit.toString())
                q?.let { put("q", it) }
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
        return client.get("api/v1/queries/find-items", query, ItemPageDto.serializer())
    }

    /** Every project: the server answers in windows, so keep asking while it names a next offset. */
    suspend fun projects(): AppResult<ProjectListDto> = allPages(
        fetch = { offset ->
            client.post(
                "api/v1/projects/list",
                """{"limit":$LIST_PAGE,"offset":$offset}""",
                strategy = ProjectListDto.serializer()
            )
        },
        nextOffset = { it.nextOffset },
        // Offset windows can overlap when a project is added or removed between two pages.
        join = { all, page ->
            all.copy(projects = (all.projects + page.projects).distinctBy { it.id }, nextOffset = page.nextOffset)
        }
    )

    suspend fun tags(): AppResult<TagListDto> = allPages(
        fetch = { offset ->
            client.post("api/v1/tags/list", """{"offset":$offset}""", strategy = TagListDto.serializer())
        },
        nextOffset = { it.nextOffset },
        join = { all, page ->
            all.copy(tags = (all.tags + page.tags).distinctBy { it.name }, nextOffset = page.nextOffset)
        }
    )

    private suspend fun <D> allPages(
        fetch: suspend (Int) -> AppResult<D>,
        nextOffset: (D) -> Int?,
        join: (D, D) -> D
    ): AppResult<D> {
        var merged: D? = null
        var offset = 0
        repeat(MAX_LIST_PAGES) {
            when (val page = fetch(offset)) {
                is AppResult.Failure -> return page
                is AppResult.Success -> {
                    val all = merged?.let { join(it, page.value) } ?: page.value
                    merged = all
                    offset = nextOffset(page.value) ?: return AppResult.Success(all)
                }
            }
        }
        return AppResult.Success(checkNotNull(merged))
    }

    suspend fun sources(): AppResult<SourceListDto> =
        client.get("api/v1/sources", strategy = SourceListDto.serializer())

    suspend fun itemView(id: String): AppResult<ItemViewDto> =
        client.get("api/v1/items/$id/view", strategy = ItemViewDto.serializer())

    suspend fun itemHistory(id: String): AppResult<HistoryDto> =
        client.get("api/v1/items/$id/history", mapOf("limit" to "50"), HistoryDto.serializer())

    suspend fun itemComments(id: String): AppResult<CommentsDto> =
        client.get("api/v1/items/$id/comments", mapOf("limit" to PAGE_SIZE.toString()), CommentsDto.serializer())

    suspend fun itemAttachments(id: String): AppResult<AttachmentsDto> =
        client.get("api/v1/items/$id/attachments", strategy = AttachmentsDto.serializer())

    /** One page of notes, newest first; the first page also asks for the total (servers that count it). */
    suspend fun notes(cursor: String? = null): AppResult<ItemPageDto> {
        val query = buildMap {
            put("is_task", "false")
            put("compact", "true")
            put("order_by", "updated")
            put("order", "desc")
            put("limit", NOTES_LIST_PAGE.toString())
            if (cursor == null) put("with_total", "true")
            cursor?.let { put("cursor", it) }
        }
        return client.get("api/v1/queries/find-items", query, ItemPageDto.serializer())
    }

    /** One page of archived items. An older server ignores `archived_only` and sends every item; the caller filters. */
    suspend fun archived(cursor: String? = null): AppResult<ItemPageDto> {
        val query = buildMap {
            put("include_archived", "true")
            put("archived_only", "true")
            put("compact", "true")
            put("order_by", "updated")
            put("order", "desc")
            put("limit", ARCHIVE_PAGE.toString())
            cursor?.let { put("cursor", it) }
        }
        return client.get("api/v1/queries/find-items", query, ItemPageDto.serializer())
    }

    suspend fun tasksByProject(): AppResult<TasksByProjectDto> =
        client.get("api/v1/tasks/by-project", strategy = TasksByProjectDto.serializer())

    suspend fun projectView(id: String): AppResult<ProjectViewDto> =
        client.get("api/v1/projects/$id/view", strategy = ProjectViewDto.serializer())

    suspend fun inbox(): AppResult<InboxDto> =
        client.get("api/v1/inbox/changes", mapOf("limit" to INBOX_PAGE.toString()), InboxDto.serializer())

    suspend fun activity(): AppResult<ActivityDto> =
        client.get("api/v1/activity/feed", mapOf("limit" to "50", "days" to "30"), ActivityDto.serializer())

    /** The whole graph (Tree), or a map view: `view=map`, `project_id=…`, `clusters=1` (servers with map views). */
    suspend fun graph(query: Map<String, String> = emptyMap()): AppResult<GraphDto> =
        client.get("api/v1/graph", query, GraphDto.serializer())

    suspend fun stats(): AppResult<StatsDto> =
        client.get("api/v1/queries/stats", mapOf("days" to "14"), StatsDto.serializer())

    suspend fun agentKeys(): AppResult<AgentKeysDto> =
        client.get("api/v1/agents/connected-keys", strategy = AgentKeysDto.serializer())

    suspend fun agentRules(): AppResult<AgentRulesDto> =
        client.get("api/v1/agents/rules", strategy = AgentRulesDto.serializer())

    suspend fun search(text: String): AppResult<ItemPageDto> =
        client.post(
            "api/v1/queries/search",
            query = mapOf("text" to text, "compact" to "true", "limit" to SEARCH_PAGE.toString()),
            strategy = ItemPageDto.serializer()
        )

    suspend fun palette(text: String): AppResult<PaletteDto> =
        client.get("api/v1/palette", mapOf("q" to text), PaletteDto.serializer())

    suspend fun pins(): AppResult<PinsDto> = client.get("api/v1/pins", strategy = PinsDto.serializer())

    suspend fun createItem(request: CreateItemRequestDto): AppResult<ItemDto> = client.post(
        "api/v1/items",
        ApiClient.defaultJson.encodeToString(CreateItemRequestDto.serializer(), request),
        strategy = ItemDto.serializer()
    )

    suspend fun setDue(itemId: String, due: String): AppResult<ItemDto> = client.patch(
        "api/v1/items/$itemId",
        ApiClient.defaultJson.encodeToString(DueRequestDto.serializer(), DueRequestDto(due)),
        ItemDto.serializer()
    )

    suspend fun setRepeat(itemId: String, rule: String): AppResult<ChangedDto> = client.post(
        "api/v1/items/$itemId/repeat",
        ApiClient.defaultJson.encodeToString(RepeatRequestDto.serializer(), RepeatRequestDto(rule)),
        strategy = ChangedDto.serializer()
    )

    suspend fun setPlan(itemId: String, day: String, evening: Boolean): AppResult<ChangedDto> = client.post(
        "api/v1/items/$itemId/plan",
        ApiClient.defaultJson.encodeToString(PlanRequestDto.serializer(), PlanRequestDto(day, evening)),
        strategy = ChangedDto.serializer()
    )

    suspend fun setPriority(itemId: String, level: String): AppResult<PriorityResultDto> = client.post(
        "api/v1/items/$itemId/priority",
        ApiClient.defaultJson.encodeToString(PriorityRequestDto.serializer(), PriorityRequestDto(level)),
        strategy = PriorityResultDto.serializer()
    )

    suspend fun createProject(request: CreateProjectRequestDto): AppResult<ProjectDto> = client.post(
        "api/v1/projects/create",
        ApiClient.defaultJson.encodeToString(CreateProjectRequestDto.serializer(), request),
        strategy = ProjectDto.serializer()
    )

    suspend fun createTag(name: String): AppResult<TagCreatedDto> = client.post(
        "api/v1/tags/create",
        ApiClient.defaultJson.encodeToString(CreateTagRequestDto.serializer(), CreateTagRequestDto(name)),
        strategy = TagCreatedDto.serializer()
    )

    // The answers to these calls are not read, only whether the server accepted them, so any JSON body is fine.
    suspend fun markDone(itemId: String, force: Boolean): AppResult<Unit> =
        postJson("items/$itemId/done", DoneRequestDto.serializer(), DoneRequestDto(force))

    suspend fun reopen(itemId: String): AppResult<Unit> = action("items/$itemId/undone")

    suspend fun snooze(itemId: String, until: String): AppResult<Unit> =
        postJson("items/$itemId/snooze", SnoozeRequestDto.serializer(), SnoozeRequestDto(until))

    suspend fun unsnooze(itemId: String): AppResult<Unit> = action("items/$itemId/unsnooze")

    suspend fun archive(itemId: String): AppResult<Unit> = action("items/$itemId/archive")

    suspend fun restore(itemId: String): AppResult<Unit> = action("items/$itemId/restore")

    suspend fun pin(itemId: String): AppResult<Unit> = action("items/$itemId/pin")

    suspend fun unpin(itemId: String): AppResult<Unit> = action("items/$itemId/unpin")

    suspend fun editItem(itemId: String, patch: ItemPatchDto): AppResult<Unit> = client.patch(
        "api/v1/items/$itemId",
        ApiClient.defaultJson.encodeToString(ItemPatchDto.serializer(), patch),
        JsonElement.serializer()
    ).map { }

    suspend fun tickBodyTask(itemId: String, line: Int, checked: Boolean): AppResult<Unit> = postJson(
        "items/$itemId/body/task",
        BodyTaskRequestDto.serializer(),
        BodyTaskRequestDto(line, checked)
    )

    suspend fun uploadAttachment(itemId: String, fileName: String, contentBase64: String): AppResult<Unit> = postJson(
        "items/$itemId/attachments",
        AttachmentUploadDto.serializer(),
        AttachmentUploadDto(fileName, contentBase64)
    )

    suspend fun deleteAttachment(id: String): AppResult<Unit> =
        client.delete("api/v1/attachments/$id", JsonElement.serializer()).map { }

    suspend fun addComment(itemId: String, body: String): AppResult<Unit> =
        postJson("items/$itemId/comments", CommentRequestDto.serializer(), CommentRequestDto(body))

    suspend fun acceptChange(changeId: Long): AppResult<Unit> = action("inbox/changes/$changeId/accept")

    suspend fun revertChange(changeId: Long): AppResult<Unit> = action("inbox/changes/$changeId/revert")

    suspend fun acceptAllChanges(): AppResult<Unit> = action("inbox/changes/accept-all")

    suspend fun manageTag(action: String, name: String, newName: String?): AppResult<Unit> =
        postJson("tags/manage", ManageTagRequestDto.serializer(), ManageTagRequestDto(action, name, newName))

    suspend fun savedViews(): AppResult<SavedViewsDto> =
        client.get("api/v1/saved-views", strategy = SavedViewsDto.serializer())

    /** [state] values are strings except the two switches, which the server stores as booleans. */
    suspend fun createSavedView(name: String, state: Map<String, String>): AppResult<Unit> =
        client.post("api/v1/saved-views", savedViewBody(name, state), strategy = JsonElement.serializer()).map { }

    suspend fun deleteSavedView(id: String): AppResult<Unit> =
        client.delete("api/v1/saved-views/$id", JsonElement.serializer()).map { }

    suspend fun addLink(fromId: String, toId: String): AppResult<Unit> =
        postJson("links", LinkRequestDto.serializer(), LinkRequestDto(fromId, toId, DEFAULT_LINK_TYPE))

    suspend fun removeLink(fromId: String, toId: String, type: String): AppResult<Unit> =
        postJson("links/remove", LinkRequestDto.serializer(), LinkRequestDto(fromId, toId, type))

    /** [blockerId] must be finished before [blockedId] can be. */
    suspend fun addDependency(blockerId: String, blockedId: String): AppResult<Unit> =
        postJson("dependencies/add", DependencyRequestDto.serializer(), DependencyRequestDto(blockerId, blockedId))

    suspend fun removeDependency(blockerId: String, blockedId: String): AppResult<Unit> =
        postJson("dependencies/remove", DependencyRequestDto.serializer(), DependencyRequestDto(blockerId, blockedId))

    suspend fun setRule(rule: String, enabled: Boolean): AppResult<Unit> =
        postJson("agents/rules", RuleRequestDto.serializer(), RuleRequestDto(rule, enabled))

    suspend fun syncSource(name: String): AppResult<SyncResultDto> = client.post(
        "api/v1/sources/sync-source",
        ApiClient.defaultJson.encodeToString(SourceNameRequestDto.serializer(), SourceNameRequestDto(name)),
        strategy = SyncResultDto.serializer()
    )

    suspend fun deleteArchived(ids: List<String>): AppResult<Unit> =
        postJson("archive/delete", DeleteForeverRequestDto.serializer(), DeleteForeverRequestDto(ids))

    suspend fun emptyArchive(): AppResult<Unit> =
        postJson("archive/empty", EmptyArchiveRequestDto.serializer(), EmptyArchiveRequestDto("EMPTY ARCHIVE"))

    suspend fun syncAllSources(): AppResult<Unit> = action("sources/sync-all/wait")

    private suspend fun action(path: String): AppResult<Unit> =
        client.post("api/v1/$path", strategy = JsonElement.serializer()).map { }

    private suspend fun <B> postJson(path: String, serializer: SerializationStrategy<B>, body: B): AppResult<Unit> =
        client.post(
            "api/v1/$path",
            ApiClient.defaultJson.encodeToString(serializer, body),
            strategy = JsonElement.serializer()
        ).map { }

    /** Items created since [createdAfter] (the server's ISO text), compact, to look for one that may already exist. */
    suspend fun createdAfter(createdAfter: String): AppResult<ItemPageDto> = client.get(
        "api/v1/queries/find-items",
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
        const val SEARCH_PAGE = 50
        const val ARCHIVE_PAGE = 500

        /** The most changes the server returns in one answer; the Inbox asks for all of them. */
        const val INBOX_PAGE = 500
        private const val LIST_PAGE = 500
        private const val MAX_LIST_PAGES = 20
    }
}

private val SWITCH_KEYS = setOf("showDone", "mine")

/** The request body for a new saved view; the server refuses a switch sent as text. */
internal fun savedViewBody(name: String, state: Map<String, String>): String = buildJsonObject {
    put("name", name)
    put(
        "state",
        buildJsonObject {
            state.forEach { (key, value) ->
                if (key in SWITCH_KEYS) put(key, value == "true") else put(key, value)
            }
        }
    )
}.toString()
