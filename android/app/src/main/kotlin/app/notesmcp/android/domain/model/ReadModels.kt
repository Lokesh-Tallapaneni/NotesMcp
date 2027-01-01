package app.notesmcp.android.domain.model

import app.notesmcp.android.domain.format.Markdown
import app.notesmcp.android.domain.format.MarkdownBlock
/** A note or task in a plain list: Notes, Archive, Search. [preview] is the first line of the body. */
/** The Notes list as read so far: [total] notes on the server (when it says), [more] when another page exists. */
data class NotesPage(val notes: List<NoteSummary>, val total: Int?, val more: Boolean) {
    /** Notes not read yet, for "Load more (N left)"; 0 when none or unknown. */
    val left: Int get() = if (more) ((total ?: 0) - notes.size).coerceAtLeast(0) else 0

    /** How many there are in all: the server's total when it gave one, never fewer than are listed. */
    val count: Int get() = maxOf(total ?: 0, notes.size)
}

data class NoteSummary(
    val id: String,
    val title: String,
    val preview: String,
    val updatedAt: String,
    val source: String,
    val isTask: Boolean,
    val done: Boolean,
    val archived: Boolean,
    /** Created on this phone and not sent yet. */
    val pending: Boolean = false,
    /** Pinned notes are listed first, whatever their age. */
    val pinned: Boolean = false,
    /** When it was pinned: the newest pin is listed first. */
    val pinnedAt: String? = null,
    /** Empty when the server does not send names (older servers) or the note has none. */
    val tags: List<String> = emptyList(),
    /** How people quote it: "#123", or its source's own number; null until the server says. */
    val ref: String? = null,
    /** A task's due time, where the list sends one (search); its row then says when it is due. */
    val dueAt: String? = null
)

/** Who made a change: a person (shown as "You"), an agent (by its key's label) or the server itself. */
enum class ActorKind {
    PERSON,
    AGENT,
    SYSTEM,

    /** A sync brought the change in from a provider; the label is the provider's name. */
    SOURCE,

    /** An older server did not say. */
    UNKNOWN;

    companion object {
        fun parse(wire: String?): ActorKind = when (wire) {
            "person" -> PERSON
            "agent" -> AGENT
            "system" -> SYSTEM
            "source" -> SOURCE
            else -> UNKNOWN
        }
    }
}

data class ChangeInfo(
    val op: String,
    val actor: String,
    val at: String,
    val kind: ActorKind = ActorKind.UNKNOWN,
    val diff: List<DiffLine> = emptyList()
)

/** A file attached to an item. */
data class ItemAttachment(val id: String, val name: String, val sizeBytes: Long, val mimeType: String = "")

/**
 * A comment on an item or a record. [id] is set on one the server keeps (a local item's or a record's); [editable]
 * means this key wrote it (or is the owner's), so it can be edited or deleted.
 */
data class ItemComment(
    val author: String,
    val body: String,
    val at: String,
    val id: String? = null,
    val authorKind: String = "source",
    val edited: Boolean = false,
    val editable: Boolean = false
) {
    /** Written by the person using this server, shown as "You" like on the web. */
    val byYou: Boolean get() = authorKind == "person"
}

data class RelatedItem(
    val id: String,
    val title: String,
    val done: Boolean,
    val source: String,
    val status: TaskStatus?
)

/** A link to another item; [isTask] and [done] are null when that item is gone. */
data class LinkInfo(
    val id: String,
    val title: String,
    val type: String,
    val source: String,
    val isTask: Boolean? = null,
    val done: Boolean? = null
)

data class Progress(val done: Int, val total: Int, val overdue: Int)

/** Everything the item page shows. */
data class ItemDetail(
    val id: String,
    val title: String,
    val body: String,
    val bodyTruncated: Boolean,
    val isTask: Boolean,
    val done: Boolean,
    val status: TaskStatus?,
    val daysOverdue: Int,
    val priority: Priority?,
    val dueAt: String?,
    val snoozedUntil: String?,
    val projectId: String?,
    val projectName: String?,
    val tags: List<String>,
    val source: String,
    /** How people quote the item: "#123", or its source's own number ("repo#42"). */
    val ref: String? = null,
    /** The "#123"s the body quotes that are items, to their ids (from the server, which knows them all). */
    val itemRefs: Map<String, String> = emptyMap(),
    /** The items the body's `[[Title]]` links open, by lower-cased title (the server also knows old titles). */
    val wikiLinks: Map<String, String> = emptyMap(),
    val externalUrl: String,
    val createdAt: String,
    val updatedAt: String,
    val archived: Boolean,
    val placeholder: Boolean,
    val lastChange: ChangeInfo?,
    val children: List<RelatedItem>,
    val waitsOn: List<RelatedItem>,
    val holdsUp: List<RelatedItem>,
    val progress: Progress?,
    val links: List<LinkInfo>,
    val backlinks: List<LinkInfo>,
    /**
     * The body read into blocks once, where the detail is built (off the main thread), so the item page can draw a
     * large body block by block instead of parsing and composing all of it in one frame.
     */
    val blocks: List<MarkdownBlock> = Markdown.blocks(body),
    /** Local free text or the synced source's name; null when nobody. */
    val assignee: String? = null,
    val pinned: Boolean = false,
    /** The server's phrase for how the task repeats ("Weekly"); null when it does not. */
    val repeatLabel: String? = null,
    /** The stored rule ("weeks:1"), so the Repeat sheet can mark the current choice. */
    val repeatRule: String? = null,
    /** The day planned for (ISO date) and whether for its evening, so the Plan sheet can mark it. */
    val planDay: String? = null,
    val planEvening: Boolean = false
)

data class ProjectSummary(
    val id: String,
    val name: String,
    val archived: Boolean,
    val parentId: String? = null,
    /** Open tasks in the project; null when the server cannot say (no `tasks/by-project`). */
    val openTasks: Int? = null,
    val nextDue: ProjectNextDue? = null
)

/** A project's open task that is due first, as the Projects list names it. */
data class ProjectNextDue(val id: String, val title: String, val dueAt: String, val daysOverdue: Int)

data class ProjectUpdate(
    val id: String,
    val author: String,
    val body: String,
    val health: String?,
    val createdAt: String
)

data class ProjectDetail(
    val id: String,
    val name: String,
    val archived: Boolean,
    val done: Int,
    val total: Int,
    val overdue: Int,
    val waiting: Int,
    val health: String?,
    val healthReported: Boolean,
    val targetAt: String?,
    val daysToTarget: Int?,
    val updates: List<ProjectUpdate>,
    val tasks: List<TaskSummary>,
    val notes: List<NoteSummary>
)

data class TagSummary(val name: String, val itemCount: Int)

data class SourceSummary(
    val name: String,
    val identity: String,
    val isRemote: Boolean,
    val itemsTotal: Int,
    val health: String,
    val error: String?,
    val unconfigured: Boolean,
    val lastSyncAgeSecs: Long?,
    /** The name people read ("GitHub"); the server's registry title. */
    val title: String = name,
    /** The two-letter tag ("GH"); the server's registry short code. */
    val shortCode: String = name.take(2).uppercase()
) {
    /** Failing, behind or never synced; a provider never connected is offered in Settings and does not need you. */
    val needsAttention: Boolean
        get() = !unconfigured && (error != null || health in ATTENTION_HEALTH)

    private companion object {
        val ATTENTION_HEALTH = setOf("red", "amber", "grey")
    }
}

/** One field of a change: its value before and after, as text. A list (tags) is joined with [LIST_SEPARATOR]. */
data class DiffLine(val field: String, val from: String?, val to: String?) {
    companion object {
        const val LIST_SEPARATOR = ", "
    }
}

data class ChangeEntry(
    val id: Long,
    val itemId: String,
    val itemTitle: String,
    val source: String,
    val op: String,
    val actor: String,
    val at: String,
    val diff: List<DiffLine>,
    val isAgent: Boolean,
    val review: String?,
    val refused: Boolean,
    val needed: String?,
    val kind: ActorKind = ActorKind.UNKNOWN,
    /** Whether the changed item is a task, when the server said so (a created item's preview). */
    val isTask: Boolean? = null
)

data class PendingChanges(val count: Int, val changes: List<ChangeEntry>)

data class AgentKey(
    val prefix: String,
    val label: String,
    val scope: KeyScope?,
    val changesToday: Int,
    val changesWeek: Int,
    val lastUsedAt: String?,
    val expiresAt: String?,
    val kind: ActorKind = ActorKind.UNKNOWN,
    val reach: String = ""
)

data class AgentRule(val rule: String, val label: String, val enabled: Boolean)

data class AgentsOverview(
    val keys: List<AgentKey>,
    val rules: List<AgentRule>,
    val pendingReview: Int,
    val changesWeek: Int
)

data class GraphNode(
    val id: String,
    val title: String,
    val status: TaskStatus?,
    val parentId: String?,
    val dueAt: String?,
    val daysOverdue: Int,
    val waitingOn: Int,
    val source: String,
    val projectId: String? = null
)

/** The dependency map: tasks and which task blocks which. */
data class Graph(val nodes: List<GraphNode>, val blocks: List<Pair<String, String>>)

/** One item on a tree level: how many children it has and how much below it is done. */
data class TreeNode(
    val id: String,
    val title: String,
    val status: TaskStatus?,
    val children: Int,
    val doneBelow: Int,
    val totalBelow: Int,
    val source: String
)

/** A tree level read so far: its nodes, how many in all, and where the next page starts. */
data class TreeLevel(val nodes: List<TreeNode>, val total: Int, val nextCursor: String?, val looseTotal: Int? = null)

/** One project's map items in summary, for a map too large to list; [projectId] null is "No project". */
data class MapCluster(val projectId: String?, val path: String, val items: Int, val blocked: Int, val overdue: Int)

/** The Map: one list when it is small enough, else project clusters to open one at a time. */
sealed interface MapOverview {
    data class Board(val graph: Graph) : MapOverview

    data class Clusters(val total: Int, val clusters: List<MapCluster>) : MapOverview
}

/** [projectName] is the project's path ("Data › API"); [known] is false for a project missing from the list. */
data class ProjectStat(
    val projectId: String,
    val projectName: String,
    val open: Int,
    val done: Int,
    val total: Int,
    val known: Boolean = true
)

data class DayCount(val day: String, val created: Int, val done: Int)

/** [total], [open] and [done] count every item (with or without a project), so open plus done is the total. */
data class Insights(
    val total: Int,
    val open: Int,
    val done: Int,
    val byProject: List<ProjectStat>,
    val days: List<DayCount>
)

data class PaletteEntry(val kind: String, val id: String?, val label: String, val sub: String, val href: String)

/** Where choosing a Jump entry goes. Commands (admin actions such as syncing) are not offered on the phone. */
sealed interface JumpTarget {
    data class Item(val id: String) : JumpTarget

    data class Project(val id: String) : JumpTarget

    data class Tag(val name: String) : JumpTarget

    data class Record(val id: String) : JumpTarget

    /** A top-level screen, named by its web path such as "/tasks". */
    data class Screen(val path: String) : JumpTarget

    companion object {
        fun from(entry: PaletteEntry): JumpTarget? = when (entry.kind) {
            "item", "note" -> entry.id?.let { Item(it) }
            "project" -> entry.id?.let { Project(it) }
            "tag" -> Tag(entry.label.removePrefix("#"))
            "scope" -> entry.href.takeIf { it.startsWith("/") }?.let { Screen(it) }
            else -> null
        }
    }
}

/** The results of a search: matching items, Jump entries, and whether they came from saved data. */
data class SearchResults(
    val items: List<NoteSummary>,
    val jump: List<PaletteEntry>,
    val fromSavedData: Boolean,
    val records: List<RecordHit> = emptyList(),
    // Every matching record, which can be more than the first page in [records].
    val recordsTotal: Int = records.size,
    // Asks for the next page of records; null when every match is shown.
    val recordsCursor: String? = null,
    // Items that match but every list hides (archived, in an archived project, snoozed); 0 when none.
    val hiddenMatches: Int = 0,
    // A search that found nothing: a close spelling that does match, and how many results it has.
    val didYouMean: String? = null,
    val didYouMeanCount: Int = 0
)

/** The Inbox: open tasks with no project and no date, newest capture first, as on the web. */
data class InboxTasks(val tasks: List<TaskSummary>, val total: Int, val more: Boolean) {
    /** Tasks not read yet, for "Load more (N left)"; 0 when none. */
    val left: Int get() = if (more) (total - tasks.size).coerceAtLeast(0) else 0
}

/** What Review merges: agent changes to review, sources needing attention, and due or woken tasks. */
/** Review holds the agents' changes waiting for Keep or Undo, as on the web; its badge counts only these. */
data class ReviewContent(
    val changes: List<ChangeEntry>,
    /** Every change still waiting on the server, which Keep all keeps; the list holds only the first page. */
    val changesWaiting: Int = changes.size
)

/** Open work for one project, as the Today table shows it. Progress is done over open plus done. */
/** One project's open work on Today; [projectId] is null for the "No project" row, which opens nothing. */
data class ProjectLoad(
    val project: String,
    val open: Int,
    val overdue: Int,
    val waiting: Int,
    val done: Int,
    val projectId: String? = null
) {
    val progress: Float get() = if (open + done == 0) 0f else done.toFloat() / (open + done)
}

data class WeekNumbers(val done: Int, val doneLastWeek: Int, val overdue: Int, val open: Int)

data class RecentChange(val kind: String, val itemId: String, val title: String, val at: String)

data class PinnedNote(val id: String, val title: String)

/** Everything on Today below the task lists. */
data class TodayExtras(
    val byProject: List<ProjectLoad>,
    val days: List<DayCount>,
    val week: WeekNumbers,
    val recent: List<RecentChange>,
    val pinned: List<PinnedNote>
)

/** A key that can reach the server: a phone, a browser's app or an AI tool. [lastUsedAt] is null when never used. */
data class ConnectedKey(
    val prefix: String,
    val label: String,
    val kind: KeyKind?,
    val scope: KeyScope?,
    val lastUsedAt: String?
) {
    /** A phone key got by signing in with the password: signing out every browser ends it too. */
    val signedInWithPassword: Boolean get() = label == SIGNED_IN_PHONE_LABEL

    companion object {
        /** The server's label for such a key (services/connect_phone.py SIGNED_IN_PHONE_LABEL). */
        const val SIGNED_IN_PHONE_LABEL = "Phone (signed in with the password)"
    }
}
