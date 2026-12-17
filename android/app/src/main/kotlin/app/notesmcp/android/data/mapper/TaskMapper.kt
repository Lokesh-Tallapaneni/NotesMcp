package app.notesmcp.android.data.mapper

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.local.ItemEntity
import app.notesmcp.android.data.local.ItemStatusEntity
import app.notesmcp.android.data.local.ItemTagEntity
import app.notesmcp.android.data.local.ItemWithDetails
import app.notesmcp.android.data.local.NavCountsEntity
import app.notesmcp.android.data.local.ScopedItem
import app.notesmcp.android.data.local.SyncedItem
import app.notesmcp.android.data.remote.dto.NavCountsDto
import app.notesmcp.android.data.remote.dto.NavProjectDto
import app.notesmcp.android.data.remote.dto.SlimTaskDto
import app.notesmcp.android.data.remote.dto.TaskRowDto
import app.notesmcp.android.domain.format.Markdown
import app.notesmcp.android.domain.model.NavCounts
import app.notesmcp.android.domain.model.NavProject
import app.notesmcp.android.domain.model.Priority
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json

/** A task row from tasks/view or today/view. An unknown status is an error, never a silent default. */
fun TaskRowDto.toSyncedItem(syncedAt: Long): AppResult<SyncedItem> {
    val parsed = TaskStatus.parse(status)
        ?: return AppResult.Failure(AppError.BadResponse("unknown task status '$status'"))
    val item = ItemEntity(
        id = id,
        title = title,
        isTask = true,
        done = done,
        dueAt = dueAt,
        projectName = projectName,
        source = source,
        priority = priority,
        updatedAt = updatedAt,
        pending = false,
        syncedAt = syncedAt,
        assignedToMe = assignedToMe,
        assignee = assignee?.trim()?.ifBlank { null },
        ref = ref
    )
    val statusRow = ItemStatusEntity(id, parsed.name, daysOverdue, waitingOn, holdsUp)
    return AppResult.Success(SyncedItem(item, statusRow, tagNames))
}

/** A row that names only id, title, done and ref (Today's "holding up"). Other columns of a known item are kept. */
fun SlimTaskDto.toSyncedItem(syncedAt: Long): SyncedItem = SyncedItem(
    item = ItemEntity(
        id = id,
        title = title,
        isTask = true,
        done = done,
        dueAt = null,
        projectName = null,
        source = UNKNOWN_SOURCE,
        priority = null,
        updatedAt = "",
        pending = false,
        syncedAt = syncedAt,
        ref = ref
    ),
    status = null,
    tags = emptyList(),
    partial = true
)

/**
 * Rows without a stored status (the partial rows above) are open, or done when the row says so: the server
 * lists them only because other tasks wait on them.
 */
fun ItemWithDetails.toTaskSummary(): TaskSummary = summary(item, status, tags)

/** A row read straight from the server (a search), without going through the saved list. */
fun SyncedItem.toTaskSummary(): TaskSummary = summary(item, status, tags.map { ItemTagEntity(item.id, it) })

fun ScopedItem.toTaskSummary(): TaskSummary = summary(item, status, tags)

private fun summary(item: ItemEntity, status: ItemStatusEntity?, tags: List<ItemTagEntity>): TaskSummary {
    val stored = status?.let { TaskStatus.parse(it.status) }
    return TaskSummary(
        id = item.id,
        title = Markdown.plainTitle(item.title),
        status = stored ?: if (item.done) TaskStatus.DONE else TaskStatus.OPEN,
        daysOverdue = status?.daysOverdue ?: 0,
        dueAt = item.dueAt,
        done = item.done,
        projectName = item.projectName,
        source = item.source,
        tags = tags.map { it.tagName }.sorted(),
        priority = Priority.parse(item.priority),
        waitingOn = status?.waitingOn ?: 0,
        holdsUp = status?.holdsUp ?: 0,
        pending = item.pending,
        assignedToMe = item.assignedToMe,
        assignee = item.assignee,
        ref = item.ref
    )
}

fun NavCountsDto.toEntity() = NavCountsEntity(
    inbox = unsorted,
    tasks = tasks,
    notes = notes,
    today = today,
    sourcesAttention = sourcesAttention,
    timezone = timezone,
    review = review,
    agents = agents,
    pagesInUse = pagesInUse?.joinToString(","),
    projects = navProjectsJson.encodeToString(NAV_PROJECTS, projects)
)

fun NavCountsEntity.toDomain() = NavCounts(
    inbox,
    tasks,
    notes,
    today,
    sourcesAttention,
    review,
    agents,
    pagesInUse = pagesInUse?.split(",")?.filter { it.isNotEmpty() }?.toSet(),
    projects = projects?.let { stored ->
        navProjectsJson.decodeFromString(NAV_PROJECTS, stored).map { NavProject(it.id, it.name, it.starred) }
    }.orEmpty()
)

private val navProjectsJson = Json { ignoreUnknownKeys = true }
private val NAV_PROJECTS = ListSerializer(NavProjectDto.serializer())

private const val UNKNOWN_SOURCE = "local"
