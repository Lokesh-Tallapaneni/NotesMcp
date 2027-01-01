package app.notesmcp.android.data.remote.dto

import kotlinx.serialization.DeserializationStrategy
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.SerializationException
import kotlinx.serialization.descriptors.SerialDescriptor
import kotlinx.serialization.encoding.Decoder
import kotlinx.serialization.json.JsonDecoder
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject

/** The full item page: the item plus everything the screen shows around it. */
@Serializable
data class ItemViewDto(
    val item: ItemDto,
    @SerialName("project_name") val projectName: String? = null,
    @SerialName("tag_names") val tagNames: List<String> = emptyList(),
    @SerialName("external_url") val externalUrl: String = "",
    val source: String,
    @SerialName("last_changed") val lastChanged: LastChangedDto? = null,
    val links: LinksDto = LinksDto(),
    val relationships: RelationshipsDto? = null,
    @SerialName("days_overdue") val daysOverdue: Int = 0,
    val placeholder: Boolean = false,
    val priority: String? = null,
    val status: String? = null,
    val repeat: RepeatDto? = null,
    /** The day the task is planned for, and whether for that evening; null when it is not planned. */
    val plan: PlanDto? = null,
    /** Each "#123" the body quotes that names an item, to its id; other numbers are not links. */
    @SerialName("item_refs") val itemRefs: Map<String, String> = emptyMap(),
    /** Each `[[Title]]` in the body that names one item, by lower-cased title, to its id. */
    val wikilinks: Map<String, String> = emptyMap()
)

@Serializable
data class PlanDto(val day: String, val evening: Boolean = false)

/** How a task repeats: [label] is the server's phrase ("Weekly"); [managedBy] names a source that repeats it. */
@Serializable
data class RepeatDto(
    val rule: String? = null,
    val label: String = "",
    @SerialName("managed_by") val managedBy: String? = null
)

@Serializable
data class LastChangedDto(
    val actor: String = "",
    val op: String = "",
    val at: String = "",
    @SerialName("actor_kind") val actorKind: String? = null
)

@Serializable
data class LinkDto(
    @SerialName("item_id") val itemId: String,
    @SerialName("link_type") val linkType: String = "",
    @SerialName("item_title") val itemTitle: String = "",
    @SerialName("item_source") val itemSource: String = "local",
    /** Null when the linked item is gone. */
    @SerialName("item_is_task") val itemIsTask: Boolean? = null,
    @SerialName("item_done") val itemDone: Boolean? = null
)

@Serializable
data class LinksDto(val outgoing: List<LinkDto> = emptyList(), val incoming: List<LinkDto> = emptyList())

@Serializable
data class RelatedDto(
    val id: String,
    val title: String,
    val done: Boolean = false,
    val source: String,
    val status: String? = null
)

@Serializable
data class RelationshipsDto(
    val children: List<RelatedDto> = emptyList(),
    @SerialName("progress_done") val progressDone: Int = 0,
    @SerialName("progress_total") val progressTotal: Int = 0,
    @SerialName("progress_overdue") val progressOverdue: Int = 0,
    @SerialName("waits_on") val waitsOn: List<RelatedDto> = emptyList(),
    @SerialName("holds_up") val holdsUp: List<RelatedDto> = emptyList(),
    @SerialName("is_blocked") val isBlocked: Boolean = false
)

@Serializable
data class ChangeDto(
    val op: String,
    val actor: String = "",
    val at: String = "",
    /** `person`, `agent` or `system` (round 4); null from older servers. */
    @SerialName("actor_kind") val actorKind: String? = null,
    /** What the change did, field by field (`{"priority": [null, "low"]}`); null when it records none. */
    val diff: JsonObject? = null
)

@Serializable
data class HistoryDto(@SerialName("items") val changes: List<ChangeDto> = emptyList())

@Serializable
data class AttachmentDto(
    val id: String,
    @SerialName("file_name") val fileName: String,
    @SerialName("mime_type") val mimeType: String = "",
    @SerialName("size_bytes") val sizeBytes: Long = 0,
    val url: String = ""
)

@Serializable
data class AttachmentsDto(@SerialName("items") val attachments: List<AttachmentDto> = emptyList())

@Serializable
data class CountsDto(val done: Int = 0, val total: Int = 0, val overdue: Int = 0, val waiting: Int = 0)

@Serializable
data class ProjectUpdateDto(
    val id: String,
    val author: String = "",
    val body: String = "",
    val health: String? = null,
    @SerialName("created_at") val createdAt: String = ""
)

@Serializable
data class NoteRefDto(val id: String, val title: String, @SerialName("updated_at") val updatedAt: String = "")

@Serializable
data class ProjectRefDto(val id: String, val name: String, val archived: Boolean = false)

@Serializable
data class ProjectViewDto(
    val project: ProjectRefDto,
    val counts: CountsDto = CountsDto(),
    @SerialName("target_at") val targetAt: String? = null,
    @SerialName("days_to_target") val daysToTarget: Int? = null,
    val health: String? = null,
    @SerialName("health_reported") val healthReported: Boolean = false,
    val updates: List<ProjectUpdateDto> = emptyList(),
    val blocking: List<TaskRowDto> = emptyList(),
    @SerialName("next_due") val nextDue: List<TaskRowDto> = emptyList(),
    val tasks: List<TaskRowDto> = emptyList(),
    val notes: List<NoteRefDto> = emptyList()
)

@Serializable
data class ChangeEventDto(
    val id: Long,
    @SerialName("item_id") val itemId: String,
    @SerialName("item_title") val itemTitle: String = "",
    val source: String = "local",
    val op: String,
    val actor: String = "",
    val at: String = "",
    val diff: JsonObject? = null,
    /** `person`, `agent` or `system` (round 4); null from older servers. */
    @SerialName("actor_kind") val actorKind: String? = null,
    @SerialName("is_agent") val isAgent: Boolean = false,
    /** What a created item looks like now; says whether it is a task (only creates carry it). */
    val preview: ChangePreviewDto? = null,
    /** Whether the item is a task; null when it no longer exists, absent from older servers. */
    @SerialName("is_task") val isTask: Boolean? = null
)

@Serializable
data class ChangePreviewDto(@SerialName("is_task") val isTask: Boolean? = null)

@Serializable
data class ReviewDto(
    @SerialName("total") val count: Int = 0,
    @SerialName("items") val changes: List<ChangeEventDto> = emptyList()
)

@Serializable
data class ActivityEventDto(
    val id: Long,
    @SerialName("item_id") val itemId: String,
    @SerialName("item_title") val itemTitle: String = "",
    val source: String = "local",
    val op: String,
    val actor: String = "",
    val at: String = "",
    @SerialName("is_agent") val isAgent: Boolean = false,
    /** `person`, `agent` or `system` (round 4); null from older servers. */
    @SerialName("actor_kind") val actorKind: String? = null,
    val diff: JsonObject? = null,
    val review: String? = null,
    val refused: Boolean = false,
    val needed: String? = null,
    /** Whether the item is a task; null when it no longer exists, absent from older servers. */
    @SerialName("is_task") val isTask: Boolean? = null
)

@Serializable
data class ActivityDto(
    @SerialName("next_cursor") val nextCursor: String? = null,
    @SerialName("items") val events: List<ActivityEventDto> = emptyList()
)

@Serializable
data class GraphNodeDto(
    val id: String,
    val title: String,
    val status: String? = null,
    @SerialName("due_at") val dueAt: String? = null,
    @SerialName("days_overdue") val daysOverdue: Int = 0,
    val source: String,
    @SerialName("parent_id") val parentId: String? = null,
    @SerialName("waiting_on") val waitingOn: Int = 0,
    @SerialName("is_task") val isTask: Boolean = true,
    /** Map views: the item's project, so a project's map can tell its own items from linked ones elsewhere. */
    @SerialName("project_id") val projectId: String? = null
)

/** One page of the whole graph (`GET /graph`): nodes by id, and the edges whose blocker is on the page. */
@Serializable
data class GraphPageDto(
    val items: List<GraphNodeDto> = emptyList(),
    val blocks: List<List<String>> = emptyList(),
    @SerialName("next_cursor") val nextCursor: String? = null
)

@Serializable
data class GraphDto(
    val nodes: List<GraphNodeDto> = emptyList(),
    val blocks: List<List<String>> = emptyList(),
    /** `map` or `clusters` from servers with map views; null from older servers (the full graph). */
    val view: String? = null,
    /** Map items in scope (map views). */
    val total: Int = 0,
    /** Above this many map items the server suggests clusters instead of one board. */
    val threshold: Int = 0,
    val clusters: List<MapClusterDto> = emptyList()
)

/** One project's share of the map, for graphs too large to list at once. */
@Serializable
data class MapClusterDto(
    @SerialName("project_id") val projectId: String? = null,
    val name: String = "",
    val path: String = "",
    val nodes: Int = 0,
    val open: Int = 0,
    val blocked: Int = 0,
    val overdue: Int = 0
)

@Serializable
data class SourceStatsDto(
    val total: Int = 0,
    @SerialName("open_all") val openAll: Int = 0,
    @SerialName("open_tasks") val openTasks: Int = 0,
    val done: Int = 0
)

@Serializable
data class StatsDto(
    val total: Int = 0,
    @SerialName("by_source") val bySource: Map<String, SourceStatsDto> = emptyMap(),
    @SerialName("by_project") val byProject: Map<String, SourceStatsDto> = emptyMap(),
    @SerialName("created_per_day") val createdPerDay: Map<String, Int> = emptyMap(),
    @SerialName("done_per_day") val donePerDay: Map<String, Int> = emptyMap()
)

@Serializable
data class AgentKeyDto(
    val prefix: String,
    val label: String = "",
    val scope: String? = null,
    @SerialName("changes_today") val changesToday: Int = 0,
    @SerialName("changes_week") val changesWeek: Int = 0,
    @SerialName("last_used_at") val lastUsedAt: String? = null,
    @SerialName("expires_at") val expiresAt: String? = null,
    /** "agent" (an AI tool, its changes can be held for review) or "person". */
    val kind: String? = null,
    /** The projects and action groups the key is limited to, in one line; empty for a key with no limits. */
    val reach: String = ""
)

@Serializable
data class AgentKeysDto(
    @SerialName("items") val keys: List<AgentKeyDto> = emptyList(),
    @SerialName("changes_week") val changesWeek: Int = 0,
    @SerialName("pending_review") val pendingReview: Int = 0
)

@Serializable
data class AgentRuleDto(val rule: String, val label: String = "", val enabled: Boolean = false)

@Serializable
data class AgentRulesDto(val rules: List<AgentRuleDto> = emptyList())

@Serializable
data class PaletteItemDto(
    val kind: String,
    val id: String? = null,
    val label: String,
    val sub: String = "",
    val href: String = ""
)

@Serializable
data class PaletteDto(val items: List<PaletteItemDto> = emptyList())

/** The open task in a project that is due first; [daysOverdue] is 0 unless it is late. */
@Serializable
data class NextDueDto(
    val id: String,
    val title: String,
    @SerialName("due_at") val dueAt: String,
    @SerialName("days_overdue") val daysOverdue: Int = 0
)

/** One project's open-task figures from `tasks/by-project`. */
@Serializable
data class ProjectTaskFiguresDto(
    val open: Int = 0,
    val overdue: Int = 0,
    val waiting: Int = 0,
    @SerialName("next_due") val nextDue: NextDueDto? = null
)

/** `tasks/by-project`: figures per project id; a project with no open task is left out. */
@Serializable
data class TasksByProjectDto(val projects: Map<String, ProjectTaskFiguresDto> = emptyMap())

/** The project list and, from servers that have `tasks/by-project`, the open-task count of each. */
@Serializable
data class ProjectsWithCountsDto(val projects: ProjectListDto, val counts: TasksByProjectDto? = null)

/** Two answers saved together: the Insights screen needs project names as well as the counts. */
@Serializable
data class InsightsRawDto(val stats: StatsDto, val projects: ProjectListDto)

/** One `today/view` answer read as the task lists and the extras beside them, so the two always agree. */
data class TodayAnswer(val lists: TodayDto, val extras: TodayExtrasDto)

/** Decodes a single response body into both halves of [TodayAnswer]. */
object TodayAnswerReader : DeserializationStrategy<TodayAnswer> {
    override val descriptor: SerialDescriptor = JsonElement.serializer().descriptor

    override fun deserialize(decoder: Decoder): TodayAnswer {
        val input = decoder as? JsonDecoder ?: throw SerializationException("today/view is read as JSON only")
        val element = input.decodeJsonElement()
        return TodayAnswer(
            input.json.decodeFromJsonElement(TodayDto.serializer(), element),
            input.json.decodeFromJsonElement(TodayExtrasDto.serializer(), element)
        )
    }
}

/** The parts of `today/view` that sit beside the task lists: workload, the 14-day chart, the week, recent edits. */
@Serializable
data class TodayExtrasDto(
    @SerialName("by_project") val byProject: List<ProjectLoadDto> = emptyList(),
    @SerialName("created_per_day") val createdPerDay: Map<String, Int> = emptyMap(),
    @SerialName("done_per_day") val donePerDay: Map<String, Int> = emptyMap(),
    val week: WeekDto = WeekDto(),
    val recent: List<RecentDto> = emptyList(),
    @SerialName("pinned_notes") val pinnedNotes: List<PinnedNoteDto> = emptyList()
)

@Serializable
data class ProjectLoadDto(
    val project: String,
    @SerialName("project_id") val projectId: String? = null,
    val open: Int = 0,
    val overdue: Int = 0,
    val waiting: Int = 0,
    val done: Int = 0
)

@Serializable
data class WeekDto(
    val done: Int = 0,
    @SerialName("done_last_week") val doneLastWeek: Int = 0,
    val overdue: Int = 0,
    val open: Int = 0
)

@Serializable
data class RecentDto(
    val kind: String = "",
    @SerialName("item_id") val itemId: String,
    @SerialName("item_title") val title: String,
    val at: String = ""
)

@Serializable
data class PinnedNoteDto(val id: String, val title: String, @SerialName("updated_at") val updatedAt: String = "")

/** One saved Tasks view. Only the choices that were set are present in [state]; booleans arrive as JSON booleans. */
@Serializable
data class SavedViewDto(
    val id: String,
    val name: String,
    val state: Map<String, JsonElement> = emptyMap(),
    /** The page the view belongs to: "tasks", or "record_type:<id>". */
    val scope: String = TASKS_SCOPE,
    /** What a record type no longer has, already left out of [state]. */
    val dropped: List<String> = emptyList()
)

const val TASKS_SCOPE = "tasks"

@Serializable
data class SavedViewsDto(@SerialName("items") val views: List<SavedViewDto> = emptyList())

/**
 * A comment: a synced item's comes from its provider (no [id]); a local item's or a record's is kept by the server,
 * which says whether this key may change it ([editable]).
 */
@Serializable
data class CommentDto(
    val body: String = "",
    val author: String = "",
    val actor: String = "",
    @SerialName("created_at") val createdAt: String = "",
    val id: String? = null,
    @SerialName("author_kind") val authorKind: String = "source",
    val edited: Boolean = false,
    val editable: Boolean = false
)

@Serializable
data class CommentsDto(@SerialName("items") val comments: List<CommentDto> = emptyList())

/** One item in `GET /tree`: its children and progress below it, for the Tree a level at a time. */
@Serializable
data class TreeNodeDto(
    val id: String,
    val title: String,
    val status: String? = null,
    @SerialName("is_task") val isTask: Boolean = true,
    @SerialName("due_at") val dueAt: String? = null,
    @SerialName("days_overdue") val daysOverdue: Int = 0,
    val source: String,
    val children: Int = 0,
    @SerialName("done_below") val doneBelow: Int = 0,
    @SerialName("total_below") val totalBelow: Int = 0,
    @SerialName("waits_on_count") val waitsOnCount: Int = 0,
    @SerialName("holds_up_count") val holdsUpCount: Int = 0
)

/** One page of a tree level. [looseTotal]: top-level items without children (top-level call only). */
@Serializable
data class TreePageDto(
    @SerialName("items") val nodes: List<TreeNodeDto> = emptyList(),
    val total: Int = 0,
    @SerialName("next_cursor") val nextCursor: String? = null,
    @SerialName("loose_total") val looseTotal: Int? = null
)
