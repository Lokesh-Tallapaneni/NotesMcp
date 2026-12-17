package app.notesmcp.android.data.remote.dto

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/** The wire shape of an item as returned by find-items, create and the single-item calls. */
@Serializable
data class ItemDto(
    val id: String,
    val title: String,
    val body: String = "",
    @SerialName("is_task") val isTask: Boolean = false,
    val done: Boolean = false,
    @SerialName("done_at") val doneAt: String? = null,
    @SerialName("due_at") val dueAt: String? = null,
    @SerialName("snoozed_until") val snoozedUntil: String? = null,
    @SerialName("project_id") val projectId: String? = null,
    @SerialName("tag_ids") val tagIds: List<String> = emptyList(),
    /** Present on list and search results from servers that send it; null elsewhere or on older servers. */
    @SerialName("tag_names") val tagNames: List<String>? = null,
    @SerialName("created_at") val createdAt: String,
    @SerialName("updated_at") val updatedAt: String,
    val archived: Boolean = false,
    val source: String = "local",
    /** This server's number for the item, and how people quote it ("#123", "repo#42"). */
    val number: Int? = null,
    val ref: String? = null,
    @SerialName("parent_id") val parentId: String? = null,
    @SerialName("body_truncated") val bodyTruncated: Boolean = false,
    /** Local free text, or the synced source's assignee name; newer servers. */
    val assignee: String? = null,
    /** Pinned to the top of the Notes list; absent on older servers. */
    val pinned: Boolean = false,
    /** When it was pinned, so the newest pin is listed first; absent when not pinned. */
    @SerialName("pinned_at") val pinnedAt: String? = null
)

/** One page of items; [nextCursor] is null on the last page. */
@Serializable
data class ItemPageDto(
    val items: List<ItemDto>,
    val total: Int? = null,
    @SerialName("next_cursor") val nextCursor: String? = null,
    /** A search that found nothing: how many items match but are archived or snoozed (the server stops at 100). */
    @SerialName("hidden_matches") val hiddenMatches: Int? = null,
    /** A search that found nothing: a close spelling that does match, and how many results it has. */
    @SerialName("did_you_mean") val didYouMean: String? = null,
    @SerialName("did_you_mean_count") val didYouMeanCount: Int? = null
)

/** A task row from the task list and Today views; carries display names the plain item does not. */
@Serializable
data class TaskRowDto(
    val id: String,
    val title: String,
    val status: String,
    @SerialName("days_overdue") val daysOverdue: Int = 0,
    @SerialName("due_at") val dueAt: String? = null,
    val done: Boolean = false,
    @SerialName("assigned_to_me") val assignedToMe: Boolean = false,
    @SerialName("project_id") val projectId: String? = null,
    @SerialName("project_name") val projectName: String? = null,
    val source: String = "local",
    /** How people quote the task: "#123", or its source's own number ("repo#42", "AB#1234"). */
    val ref: String? = null,
    @SerialName("waiting_on") val waitingOn: Int = 0,
    @SerialName("holds_up") val holdsUp: Int = 0,
    @SerialName("tag_names") val tagNames: List<String> = emptyList(),
    val priority: String? = null,
    @SerialName("updated_at") val updatedAt: String = "",
    /** The local assignee (synced rows say only [assignedToMe]); newer servers. */
    val assignee: String? = null
)

@Serializable
data class TaskListDto(
    @SerialName("items") val tasks: List<TaskRowDto>,
    val counts: Map<String, Int> = emptyMap(),
    @SerialName("done_total") val doneTotal: Int = 0,
    /** Open tasks per tab ("all", "overdue", "today", "waiting", "nodue"), counted over every row. */
    @SerialName("tab_counts") val tabCounts: Map<String, Int>? = null,
    /** Rows the query matches across all pages. */
    val total: Int? = null,
    /** The cursor of the next page, null on the last one. */
    @SerialName("next_cursor") val nextCursor: String? = null
)

/** Minimal row used where the server only names a task (Today's "holding up" group). */
@Serializable
data class SlimTaskDto(val id: String, val title: String, val done: Boolean = false, val ref: String? = null)

/** The Today screen: groups of task rows for one local day. */
@Serializable
data class TodayDto(
    val date: String,
    @SerialName("act_now") val actNow: List<TaskRowDto> = emptyList(),
    @SerialName("holding_up") val holdingUp: List<SlimTaskDto> = emptyList(),
    @SerialName("rest_of_week") val restOfWeek: List<TaskRowDto> = emptyList(),
    /** Rows here name only the task (id, title, source): the server sends no status or due date for them. */
    @SerialName("back_from_snooze") val backFromSnooze: List<SlimTaskDto> = emptyList(),
    /** Newer servers cap the overdue rows in [actNow] at the oldest 100 and say how many there are in all. */
    @SerialName("overdue_total") val overdueTotal: Int? = null,
    /** Overdue tasks left out of [actNow]; they are on the Tasks screen. */
    @SerialName("overdue_hidden") val overdueHidden: Int = 0
)

@Serializable
data class ProjectDto(
    val id: String,
    val name: String,
    @SerialName("parent_id") val parentId: String? = null,
    val archived: Boolean = false,
    @SerialName("created_at") val createdAt: String,
    @SerialName("updated_at") val updatedAt: String
)

@Serializable
data class ProjectListDto(
    @SerialName("items") val projects: List<ProjectDto>,
    val total: Int? = null,
    @SerialName("next_cursor") val nextCursor: String? = null
)

@Serializable
data class TagDto(val id: String = "", val name: String, @SerialName("item_count") val itemCount: Int = 0)

@Serializable
data class TagListDto(
    @SerialName("items") val tags: List<TagDto>,
    val total: Int? = null,
    @SerialName("next_cursor") val nextCursor: String? = null
)

/** The sidebar counters shown as badges. */
@Serializable
data class NavCountsDto(
    /** Open tasks with no project and no date: what every Inbox lists. */
    val unsorted: Int = 0,
    val tasks: Int = 0,
    val notes: Int = 0,
    val today: Int = 0,
    @SerialName("sources_attention") val sourcesAttention: Int = 0,
    /** Agent changes waiting for review (older servers send none). */
    val review: Int = 0,
    /** Agents' messages to each other waiting for your approval. */
    val agents: Int = 0,
    val timezone: String? = null,
    /** `setting`, `detected` or `fallback` (UTC because the server's zone could not be found); newer servers. */
    @SerialName("timezone_source") val timezoneSource: String? = null,
    /** Of review, agents and records, the screens with something in them; null from a server that does not say. */
    @SerialName("pages_in_use") val pagesInUse: List<String>? = null,
    /** The sidebar's projects: the starred ones in the order starred, else the busiest (none starred). */
    val projects: List<NavProjectDto> = emptyList()
)

/** One sidebar project, named by its path ("Data › API"). */
@Serializable
data class NavProjectDto(val id: String, val name: String, val starred: Boolean = false)
