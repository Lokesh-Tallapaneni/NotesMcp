package app.notesmcp.android.ui.navigation

/*
 * Where the shell can be: the top-level screen ([Destination]) and the pages opened over it ([DetailRoute]), kept as
 * text so they survive the process being recreated, plus the names links and jumps use for screens.
 */

/** A launcher shortcut or widget names a screen ("today"); an unknown name opens Today. */
internal fun destinationNamed(name: String): Destination =
    Destination.entries.firstOrNull { it.name.equals(name, ignoreCase = true) } ?: Destination.TODAY

private val PATH_TO_DESTINATION = Destination.entries.associateBy { "/" + it.name.lowercase() }

/** A jump from search or a link names a screen by its web path ("/upcoming"); an unknown path opens nothing. */
internal fun destinationAt(path: String): Destination? = PATH_TO_DESTINATION[path]

/** The pages open over a top-level screen, written one route per line. */
internal object BackStack {
    fun decode(text: String): List<DetailRoute> = text.lines().mapNotNull(DetailRoute::decode)

    fun encode(stack: List<DetailRoute>): String = stack.joinToString("\n") { it.encode() }

    /** Opens [route] on top; beside the list (two panes) another item replaces the open one instead of stacking. */
    fun push(stack: List<DetailRoute>, route: DetailRoute, twoPane: Boolean): List<DetailRoute> {
        val replace = twoPane && route is DetailRoute.Item && stack.all { it is DetailRoute.Item }
        // A run that started is its chat: the chat takes the run's place, so Back leaves both.
        val started = route is DetailRoute.AgentChat && stack.lastOrNull() is DetailRoute.AgentRun
        return if (replace) listOf(route) else (if (started) stack.dropLast(1) else stack) + route
    }

    fun pop(stack: List<DetailRoute>): List<DetailRoute> = stack.dropLast(1)

    /** A page opened from the list pane replaces whatever was open beside it, keeping the [depth] pages of the list. */
    fun openBeside(stack: List<DetailRoute>, depth: Int, route: DetailRoute): List<DetailRoute> =
        stack.take(depth) + route

    /**
     * Whether [route] is opened from a list (a top-level screen, a record type, or the list beside an item), so the
     * list it names becomes the one to step through; opened from a page, the list stays as it was.
     */
    fun opensFromList(stack: List<DetailRoute>, route: DetailRoute, twoPane: Boolean): Boolean =
        stack.isEmpty() || stack.last() is DetailRoute.RecordType || twoPane && route is DetailRoute.Item

    /** The next or previous row [id] replaces the open item or record, so Back still returns to the list. */
    fun step(stack: List<DetailRoute>, id: String): List<DetailRoute>? = when (stack.lastOrNull()) {
        is DetailRoute.Item -> stack.dropLast(1) + DetailRoute.Item(id)
        is DetailRoute.Record -> stack.dropLast(1) + DetailRoute.Record(id)
        else -> null
    }
}

/** A page opened from another page: an item or a project. */
sealed interface DetailRoute {
    data class Item(val id: String) : DetailRoute

    data class Project(val id: String) : DetailRoute

    /** One record, opened from a list, a search or another record. */
    data class Record(val id: String) : DetailRoute

    /** The records of one type in one project. */
    data class RecordType(val projectId: String, val typeName: String) : DetailRoute

    /** The form that adds a record of a type, or changes [recordId]. */
    data class RecordForm(val projectId: String, val typeName: String, val recordId: String?) : DetailRoute

    /** One chat with agents, opened from the Agents screen; at [postId] when a search found it. */
    data class AgentChat(val id: String, val postId: String? = null) : DetailRoute

    /** One agent's conversations ([group] false) or one group's, opened from its card on the Agents screen. */
    data class Conversations(val id: String, val group: Boolean) : DetailRoute

    /** One run of an automation that has not started: what it will tell its agent, with Run and Skip. */
    data class AgentRun(val id: String) : DetailRoute

    /** What one automation that asks an agent did. */
    data class Automation(val id: String) : DetailRoute

    /** The Waiting to send list. */
    data object Queue : DetailRoute

    /** The agents' connected keys, review rules and this week's summary, off the daily Agents tab. */
    data object AgentAdmin : DetailRoute

    /** One project's part of a large Map; null is the items without a project. */
    data class MapCluster(val projectId: String?, val title: String) : DetailRoute

    /** An attachment in the viewer; what it needs to download and show the file travels with it. */
    data class Attachment(val id: String, val name: String, val mimeType: String, val sizeBytes: Long) : DetailRoute

    /** Written as text so it survives the process being recreated. */
    fun encode(): String = when (this) {
        is Item -> "item:$id"
        is Project -> "project:$id"
        Queue -> "queue"
        AgentAdmin -> "agentadmin"
        is AgentChat -> postId?.let { listOf("agentchatpost", it, id).joinToString(FIELD) } ?: "agentchat:$id"
        is Conversations -> (if (group) "groupconversations:" else "agentconversations:") + id
        is AgentRun -> "agentrun:$id"
        is Automation -> "automation:$id"
        is Record -> "record:$id"
        is RecordType -> listOf("recordtype", projectId, typeName).joinToString(FIELD)
        is RecordForm -> listOf("recordform", recordId.orEmpty(), projectId, typeName).joinToString(FIELD)
        is MapCluster -> listOf("map", projectId.orEmpty(), title.replace('\n', ' ')).joinToString(FIELD)
        is Attachment -> listOf("attachment", id, sizeBytes.toString(), mimeType, name.replace('\n', ' '))
            .joinToString(FIELD)
    }

    companion object {
        fun decode(text: String): DetailRoute? = when {
            text.startsWith("item:") -> Item(text.removePrefix("item:"))
            text.startsWith("project:") -> Project(text.removePrefix("project:"))
            text == "queue" -> Queue
            text == "agentadmin" -> AgentAdmin
            text.startsWith("agentchat:") -> AgentChat(text.removePrefix("agentchat:"))
            text.startsWith("agentchatpost$FIELD") -> text.split(FIELD, limit = 3).let { AgentChat(it[2], it[1]) }
            text.startsWith("agentconversations:") -> Conversations(text.removePrefix("agentconversations:"), false)
            text.startsWith("groupconversations:") -> Conversations(text.removePrefix("groupconversations:"), true)
            text.startsWith("agentrun:") -> AgentRun(text.removePrefix("agentrun:"))
            text.startsWith("automation:") -> Automation(text.removePrefix("automation:"))
            text.startsWith("record:") -> Record(text.removePrefix("record:"))
            text.startsWith("recordtype$FIELD") -> recordTypeOf(text)
            text.startsWith("recordform$FIELD") -> recordFormOf(text)
            text.startsWith("map$FIELD") -> text.split(FIELD, limit = MAP_FIELDS).let {
                MapCluster(it.getOrNull(1)?.ifEmpty { null }, it.getOrNull(2).orEmpty())
            }
            text.startsWith("attachment$FIELD") -> attachmentOf(text)
            else -> null
        }
    }
}

private const val FIELD = "|"
private const val ATTACHMENT_FIELDS = 5
private const val MAP_FIELDS = 3
private const val AT_ID = 1
private const val AT_SIZE = 2
private const val AT_MIME = 3
private const val AT_NAME = 4

private const val RECORD_TYPE_FIELDS = 3
private const val RECORD_FORM_FIELDS = 4
private const val FORM_ID = 1
private const val FORM_PROJECT = 2
private const val FORM_TYPE = 3

/** "recordtype|project|type name": the name is last, so a name with the separator in it still reads back. */
private fun recordTypeOf(text: String): DetailRoute.RecordType? {
    val parts = text.split(FIELD, limit = RECORD_TYPE_FIELDS)
    return if (parts.size == RECORD_TYPE_FIELDS) DetailRoute.RecordType(parts[1], parts[2]) else null
}

/** "recordform|record id (empty for a new record)|project|type name": the name is last. */
private fun recordFormOf(text: String): DetailRoute.RecordForm? {
    val parts = text.split(FIELD, limit = RECORD_FORM_FIELDS)
    if (parts.size != RECORD_FORM_FIELDS) return null
    return DetailRoute.RecordForm(parts[FORM_PROJECT], parts[FORM_TYPE], parts[FORM_ID].ifEmpty { null })
}

/** "attachment|id|size|mime|name": the name is last, so a name with the separator in it still reads back. */
private fun attachmentOf(text: String): DetailRoute.Attachment? {
    val parts = text.split(FIELD, limit = ATTACHMENT_FIELDS)
    if (parts.size != ATTACHMENT_FIELDS) return null
    return DetailRoute.Attachment(parts[AT_ID], parts[AT_NAME], parts[AT_MIME], parts[AT_SIZE].toLongOrNull() ?: 0)
}
