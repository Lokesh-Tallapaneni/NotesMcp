package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.dto.ActivityEventDto
import app.notesmcp.android.data.remote.dto.AgentKeysDto
import app.notesmcp.android.data.remote.dto.AgentRulesDto
import app.notesmcp.android.data.remote.dto.AttachmentsDto
import app.notesmcp.android.data.remote.dto.ChangeEventDto
import app.notesmcp.android.data.remote.dto.CommentsDto
import app.notesmcp.android.data.remote.dto.GraphDto
import app.notesmcp.android.data.remote.dto.HistoryDto
import app.notesmcp.android.data.remote.dto.ItemDto
import app.notesmcp.android.data.remote.dto.ItemViewDto
import app.notesmcp.android.data.remote.dto.LinkDto
import app.notesmcp.android.data.remote.dto.ProjectListDto
import app.notesmcp.android.data.remote.dto.ProjectViewDto
import app.notesmcp.android.data.remote.dto.ProjectsWithCountsDto
import app.notesmcp.android.data.remote.dto.RelatedDto
import app.notesmcp.android.data.remote.dto.ReviewDto
import app.notesmcp.android.data.remote.dto.SavedViewsDto
import app.notesmcp.android.data.remote.dto.SourceDto
import app.notesmcp.android.data.remote.dto.StatsDto
import app.notesmcp.android.data.remote.dto.TASKS_SCOPE
import app.notesmcp.android.data.remote.dto.TagDto
import app.notesmcp.android.data.remote.dto.TaskRowDto
import app.notesmcp.android.data.remote.dto.TodayExtrasDto
import app.notesmcp.android.data.remote.dto.TreePageDto
import app.notesmcp.android.domain.format.Markdown
import app.notesmcp.android.domain.model.ActorKind
import app.notesmcp.android.domain.model.AgentKey
import app.notesmcp.android.domain.model.AgentRule
import app.notesmcp.android.domain.model.AgentsOverview
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.domain.model.ChangeInfo
import app.notesmcp.android.domain.model.DayCount
import app.notesmcp.android.domain.model.DiffLine
import app.notesmcp.android.domain.model.Graph
import app.notesmcp.android.domain.model.GraphNode
import app.notesmcp.android.domain.model.Insights
import app.notesmcp.android.domain.model.ItemAttachment
import app.notesmcp.android.domain.model.ItemComment
import app.notesmcp.android.domain.model.ItemDetail
import app.notesmcp.android.domain.model.KeyScope
import app.notesmcp.android.domain.model.LinkInfo
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.PendingChanges
import app.notesmcp.android.domain.model.PinnedNote
import app.notesmcp.android.domain.model.Priority
import app.notesmcp.android.domain.model.Progress
import app.notesmcp.android.domain.model.ProjectDetail
import app.notesmcp.android.domain.model.ProjectLoad
import app.notesmcp.android.domain.model.ProjectNextDue
import app.notesmcp.android.domain.model.ProjectStat
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.domain.model.ProjectUpdate
import app.notesmcp.android.domain.model.RecentChange
import app.notesmcp.android.domain.model.RelatedItem
import app.notesmcp.android.domain.model.SourceSummary
import app.notesmcp.android.domain.model.TagSummary
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.model.TodayExtras
import app.notesmcp.android.domain.model.TreeLevel
import app.notesmcp.android.domain.model.TreeNode
import app.notesmcp.android.domain.model.WeekNumbers
import app.notesmcp.android.domain.project.ProjectTree
import app.notesmcp.android.domain.task.SavedView
import app.notesmcp.android.domain.task.SavedViews
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull

private const val PREVIEW_LENGTH = 140
private const val DIFF_PAIR = 2

/** An unknown status or shape is an error at the boundary, not a silent default (the old data stays). */
private fun statusOf(value: String?): TaskStatus? =
    value?.let { TaskStatus.parse(it) ?: throw SerializationException("unknown task status '$it'") }

fun ItemDto.toNoteSummary(): NoteSummary = NoteSummary(
    id = id,
    title = Markdown.plainTitle(title),
    preview = Markdown.preview(body, PREVIEW_LENGTH, title),
    updatedAt = updatedAt,
    source = source,
    isTask = isTask,
    done = done,
    archived = archived,
    pinned = pinned,
    pinnedAt = pinnedAt,
    tags = tagNames.orEmpty(),
    ref = ref,
    dueAt = dueAt
)

fun TaskRowDto.toTaskSummary(): TaskSummary = TaskSummary(
    id = id,
    title = Markdown.plainTitle(title),
    status = statusOf(status) ?: TaskStatus.OPEN,
    daysOverdue = daysOverdue,
    dueAt = dueAt,
    done = done,
    projectName = projectName,
    source = source,
    tags = tagNames,
    priority = Priority.parse(priority),
    waitingOn = waitingOn,
    holdsUp = holdsUp,
    pending = false,
    ref = ref
)

private fun RelatedDto.toRelated() = RelatedItem(id, Markdown.plainTitle(title), done, source, statusOf(status))

private fun LinkDto.toLink() =
    LinkInfo(itemId, Markdown.plainTitle(itemTitle), linkType, itemSource, itemIsTask, itemDone)

fun ItemViewDto.toDetail(): ItemDetail = ItemDetail(
    id = item.id,
    title = item.title,
    body = item.body,
    bodyTruncated = item.bodyTruncated,
    isTask = item.isTask,
    done = item.done,
    status = if (item.isTask) statusOf(status) else null,
    daysOverdue = daysOverdue,
    priority = Priority.parse(priority),
    dueAt = item.dueAt,
    snoozedUntil = item.snoozedUntil,
    projectId = item.projectId,
    projectName = projectName,
    tags = tagNames,
    source = source,
    ref = item.ref,
    itemRefs = itemRefs,
    wikiLinks = wikilinks,
    externalUrl = externalUrl,
    createdAt = item.createdAt,
    updatedAt = item.updatedAt,
    archived = item.archived,
    placeholder = placeholder,
    lastChange = lastChanged?.let { ChangeInfo(it.op, it.actor, it.at, ActorKind.parse(it.actorKind)) },
    children = relationships?.children.orEmpty().map { it.toRelated() },
    waitsOn = relationships?.waitsOn.orEmpty().map { it.toRelated() },
    holdsUp = relationships?.holdsUp.orEmpty().map { it.toRelated() },
    progress = relationships?.takeIf { it.progressTotal > 0 }
        ?.let { Progress(it.progressDone, it.progressTotal, it.progressOverdue) },
    links = links.outgoing.map { it.toLink() },
    backlinks = links.incoming.map { it.toLink() },
    assignee = item.assignee?.trim()?.ifBlank { null },
    pinned = item.pinned,
    repeatLabel = repeat?.label?.ifBlank { null },
    repeatRule = repeat?.rule,
    planDay = plan?.day,
    planEvening = plan?.evening == true
)

fun ProjectListDto.toSummaries(): List<ProjectSummary> =
    projects.filter { !it.archived }.map { ProjectSummary(it.id, it.name, it.archived, it.parentId) }

/** With counts, a project the server left out of `tasks/by-project` has no open task (0); without, unknown (null). */
fun ProjectsWithCountsDto.toSummaries(): List<ProjectSummary> = projects.toSummaries().map { project ->
    val figures = counts?.projects?.get(project.id)
    project.copy(
        openTasks = counts?.let { figures?.open ?: 0 },
        nextDue = figures?.nextDue?.let { ProjectNextDue(it.id, it.title, it.dueAt, it.daysOverdue) }
    )
}

fun ProjectViewDto.toDetail(): ProjectDetail = ProjectDetail(
    id = project.id,
    name = project.name,
    archived = project.archived,
    done = counts.done,
    total = counts.total,
    overdue = counts.overdue,
    waiting = counts.waiting,
    health = health,
    healthReported = healthReported,
    targetAt = targetAt,
    daysToTarget = daysToTarget,
    updates = updates.map { ProjectUpdate(it.id, it.author, it.body, it.health, it.createdAt) },
    tasks = tasks.map { it.toTaskSummary() },
    notes = notes.map {
        NoteSummary(it.id, Markdown.plainTitle(it.title), "", it.updatedAt, "local", false, false, false)
    }
)

fun TagDto.toSummary() = TagSummary(name, itemCount)

private const val STATE_NOT_CONFIGURED = "not_configured"

/** The traffic light the screens show for a source's state. */
private fun SourceDto.healthLight() = when (state) {
    "failing" -> "red"
    "stale" -> "amber"
    "never_synced" -> "grey"
    else -> "green"
}

fun SourceDto.toSummary() = SourceSummary(
    name = name,
    identity = identity,
    isRemote = isRemote,
    itemsTotal = itemsTotal,
    health = healthLight(),
    error = error,
    unconfigured = state == STATE_NOT_CONFIGURED,
    lastSyncAgeSecs = lastSyncAgeSecs,
    title = title.ifBlank { name },
    shortCode = shortCode.ifBlank { name.take(2).uppercase() }
)

/**
 * A change's fields as text. Pairs become from and to; a list inside a pair (tags) is joined with
 * [DiffLine.LIST_SEPARATOR]; any other shape is kept as its JSON text.
 */
fun JsonObject?.toDiffLines(): List<DiffLine> = this?.entries.orEmpty().map { (field, value) ->
    if (value is JsonArray && value.size == DIFF_PAIR) {
        DiffLine(field, value[0].pairText(), value[1].pairText())
    } else {
        DiffLine(field, null, value.asText())
    }
}

private fun JsonElement.pairText(): String? =
    if (this is JsonArray) joinToString(DiffLine.LIST_SEPARATOR) { it.asText().orEmpty() } else asText()

private fun JsonElement.asText(): String? = when (this) {
    JsonNull -> null
    is JsonPrimitive -> contentOrNull
    else -> toString()
}

fun ChangeEventDto.toEntry() = ChangeEntry(
    id = id,
    itemId = itemId,
    itemTitle = Markdown.plainTitle(itemTitle),
    source = source,
    op = op,
    actor = actor,
    at = at,
    diff = diff.toDiffLines(),
    isAgent = isAgent,
    review = null,
    refused = false,
    needed = null,
    kind = ActorKind.parse(actorKind),
    isTask = isTask ?: preview?.isTask
)

fun ActivityEventDto.toEntry() = ChangeEntry(
    id = id,
    itemId = itemId,
    itemTitle = Markdown.plainTitle(itemTitle),
    source = source,
    op = op,
    actor = actor,
    at = at,
    diff = diff.toDiffLines(),
    isAgent = isAgent || actorKind == "agent",
    review = review,
    refused = refused,
    needed = needed,
    kind = ActorKind.parse(actorKind),
    isTask = isTask
)

/**
 * The review list holds agent changes only; the server filters (round 4), and entries an older server marks as a
 * person's, the system's or a provider sync's are dropped here too. Its count stays the server's.
 */
fun ReviewDto.toPendingChanges() = PendingChanges(
    count,
    changes.map { it.toEntry() }.filter { it.kind == ActorKind.AGENT || it.kind == ActorKind.UNKNOWN }
)

fun AgentKeysDto.toKeys(): List<AgentKey> = keys.map {
    AgentKey(
        it.prefix,
        it.label,
        KeyScope.parse(it.scope),
        it.changesToday,
        it.changesWeek,
        it.lastUsedAt,
        it.expiresAt,
        ActorKind.parse(it.kind),
        it.reach
    )
}

fun overview(keys: AgentKeysDto, rules: AgentRulesDto) = AgentsOverview(
    keys = keys.toKeys(),
    rules = rules.rules.map { AgentRule(it.rule, it.label, it.enabled) },
    pendingReview = keys.pendingReview,
    changesWeek = keys.changesWeek
)

fun TreePageDto.toLevel(previous: TreeLevel? = null) = TreeLevel(
    nodes = (
        previous?.nodes.orEmpty() + nodes.map {
            TreeNode(
                it.id,
                Markdown.plainTitle(it.title),
                statusOf(it.status),
                it.children,
                it.doneBelow,
                it.totalBelow,
                it.source
            )
        }
        ).distinctBy { it.id },
    total = total,
    nextCursor = nextCursor,
    looseTotal = looseTotal ?: previous?.looseTotal
)

fun GraphDto.toGraph() = Graph(
    nodes = nodes.map {
        GraphNode(
            it.id,
            Markdown.plainTitle(it.title),
            statusOf(it.status),
            it.parentId,
            it.dueAt,
            it.daysOverdue,
            it.waitingOn,
            it.source,
            it.projectId
        )
    },
    blocks = blocks.mapNotNull { pair -> if (pair.size == DIFF_PAIR) pair[0] to pair[1] else null }
)

/**
 * Stats joined with project paths, so sibling names that repeat stay apart. Projects missing from the list keep a
 * short id so no data is hidden.
 */
fun insights(stats: StatsDto, projects: ProjectListDto): Insights {
    val summaries = projects.toSummaries()
    val days = (stats.createdPerDay.keys + stats.donePerDay.keys).toSortedSet().map {
        DayCount(it, stats.createdPerDay[it] ?: 0, stats.donePerDay[it] ?: 0)
    }
    // Work is tasks, as on Today and the web's Insights: a note is never open or done.
    val sources = stats.bySource.values
    return Insights(
        total = sources.sumOf { it.openTasks + it.done },
        open = sources.sumOf { it.openTasks },
        done = sources.sumOf { it.done },
        byProject = stats.byProject.map { (id, counts) ->
            val path = ProjectTree.pathOf(id, summaries)
            ProjectStat(
                id,
                path ?: id.takeLast(SHORT_ID),
                counts.openTasks,
                counts.done,
                counts.openTasks + counts.done,
                known =
                path != null
            )
        }.filter { it.total > 0 }.sortedByDescending { it.total },
        days = days
    )
}

private const val SHORT_ID = 6

/** Days with any activity, oldest first (the chart's own axis fills the quiet days). */
fun TodayExtrasDto.toExtras(): TodayExtras = TodayExtras(
    byProject = byProject.map { ProjectLoad(it.project, it.open, it.overdue, it.waiting, it.done, it.projectId) },
    days = (createdPerDay.keys + donePerDay.keys).toSortedSet().map {
        DayCount(it, createdPerDay[it] ?: 0, donePerDay[it] ?: 0)
    },
    week = WeekNumbers(week.done, week.doneLastWeek, week.overdue, week.open),
    recent = recent.map { RecentChange(it.kind, it.itemId, Markdown.plainTitle(it.title), it.at) },
    pinned = pinnedNotes.map { PinnedNote(it.id, Markdown.plainTitle(it.title)) }
)

/** The Tasks page's views; a record type's views are never Tasks tabs. */
fun SavedViewsDto.toViews(): List<SavedView> = views.filter { it.scope == TASKS_SCOPE }.map { view ->
    val state = view.state.mapValues { (_, value) -> (value as? JsonPrimitive)?.content.orEmpty() }
    SavedView(view.id, view.name, SavedViews.queryOf(state))
}

fun CommentsDto.toComments(): List<ItemComment> =
    comments.map {
        ItemComment(
            author = it.author.ifBlank { it.actor },
            body = it.body,
            at = it.createdAt,
            id = it.id,
            authorKind = it.authorKind,
            edited = it.edited,
            editable = it.editable && it.id != null
        )
    }

fun HistoryDto.toChanges(): List<ChangeInfo> =
    changes.map { ChangeInfo(it.op, it.actor, it.at, ActorKind.parse(it.actorKind), it.diff.toDiffLines()) }

fun AttachmentsDto.toAttachments(): List<ItemAttachment> =
    attachments.map { ItemAttachment(it.id, it.fileName, it.sizeBytes, it.mimeType) }
