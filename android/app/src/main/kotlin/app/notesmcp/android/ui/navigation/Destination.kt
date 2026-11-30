package app.notesmcp.android.ui.navigation

import androidx.annotation.DrawableRes
import androidx.annotation.StringRes
import app.notesmcp.android.R

/** The top-level screens reachable from the bar, rail, sidebar or the phone's Menu sheet. */
enum class Destination(@StringRes val label: Int, @DrawableRes val icon: Int) {
    TODAY(R.string.nav_today, R.drawable.ic_today),
    INBOX(R.string.nav_inbox, R.drawable.ic_inbox),
    TASKS(R.string.nav_tasks, R.drawable.ic_tasks),
    NOTES(R.string.nav_notes, R.drawable.ic_notes),
    UPCOMING(R.string.nav_upcoming, R.drawable.ic_upcoming),
    PROJECTS(R.string.nav_projects, R.drawable.ic_projects),
    TREE(R.string.nav_tree, R.drawable.ic_tree),
    MAP(R.string.nav_map, R.drawable.ic_map),
    INSIGHTS(R.string.nav_insights, R.drawable.ic_insights),
    TAGS(R.string.nav_tags, R.drawable.ic_tags),
    ACTIVITY(R.string.nav_activity, R.drawable.ic_activity),
    AGENTS(R.string.nav_agents, R.drawable.ic_agents),
    SOURCES(R.string.nav_sources, R.drawable.ic_sources),
    ARCHIVE(R.string.nav_archive, R.drawable.ic_archive),
    SEARCH(R.string.nav_search, R.drawable.ic_search),
    SETTINGS(R.string.nav_settings, R.drawable.ic_settings);

    companion object {
        const val MENU_KEY = "MENU"

        /** The phone bar: Today, Inbox, Tasks, Notes, then Menu (added by the shell); Search is a header icon. */
        fun phoneBar(): List<Destination> = listOf(TODAY, INBOX, TASKS, NOTES)

        /** Pinned under the Menu's list so it is reachable without scrolling. */
        val MENU_PINNED = SETTINGS

        /** The Menu sheet: what is not on the bar, grouped as the web sidebar groups it (Workspace, System). */
        fun menuGroups(): List<MenuGroup> = listOf(
            MenuGroup(null, listOf(UPCOMING, SEARCH)),
            MenuGroup(R.string.nav_group_workspace, listOf(PROJECTS, TREE, MAP, INSIGHTS, TAGS)),
            MenuGroup(R.string.nav_group_system, listOf(ACTIVITY, AGENTS, SOURCES, ARCHIVE))
        )

        fun fromKey(key: String): Destination = entries.firstOrNull { it.name == key } ?: TODAY

        /** Screens where adding an item is not the natural action, so the + button is not drawn over them. */
        val WITHOUT_ADD_BUTTON = setOf(SEARCH, MAP, INSIGHTS, SOURCES, SETTINGS, AGENTS, ACTIVITY, ARCHIVE)

        /** Whether the + button belongs on [destination], or on [detail] when a page is open over it. */
        fun showsAddButton(destination: Destination, detail: DetailRoute?): Boolean = when (detail) {
            is DetailRoute.Item, is DetailRoute.Attachment -> false
            null -> destination !in WITHOUT_ADD_BUTTON
            else -> true
        }
    }
}

/** A heading in the phone's Menu sheet (null for the first, unheaded group) and the screens under it. */
data class MenuGroup(@StringRes val title: Int?, val destinations: List<Destination>)

/** A page opened from another page: an item or a project. */
sealed interface DetailRoute {
    data class Item(val id: String) : DetailRoute

    data class Project(val id: String) : DetailRoute

    /** The Waiting to send list. */
    data object Queue : DetailRoute

    /** One project's part of a large Map; null is the items without a project. */
    data class MapCluster(val projectId: String?, val title: String) : DetailRoute

    /** An attachment in the viewer; what it needs to download and show the file travels with it. */
    data class Attachment(val id: String, val name: String, val mimeType: String, val sizeBytes: Long) : DetailRoute

    /** Written as text so it survives the process being recreated. */
    fun encode(): String = when (this) {
        is Item -> "item:$id"
        is Project -> "project:$id"
        Queue -> "queue"
        is MapCluster -> listOf("map", projectId.orEmpty(), title.replace('\n', ' ')).joinToString(FIELD)
        is Attachment -> listOf("attachment", id, sizeBytes.toString(), mimeType, name.replace('\n', ' '))
            .joinToString(FIELD)
    }

    companion object {
        fun decode(text: String): DetailRoute? = when {
            text.startsWith("item:") -> Item(text.removePrefix("item:"))
            text.startsWith("project:") -> Project(text.removePrefix("project:"))
            text == "queue" -> Queue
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

/** "attachment|id|size|mime|name": the name is last, so a name with the separator in it still reads back. */
private fun attachmentOf(text: String): DetailRoute.Attachment? {
    val parts = text.split(FIELD, limit = ATTACHMENT_FIELDS)
    if (parts.size != ATTACHMENT_FIELDS) return null
    return DetailRoute.Attachment(parts[AT_ID], parts[AT_NAME], parts[AT_MIME], parts[AT_SIZE].toLongOrNull() ?: 0)
}
