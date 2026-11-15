package app.notesmcp.android.ui.navigation

import androidx.annotation.DrawableRes
import androidx.annotation.StringRes
import app.notesmcp.android.R

/** The top-level screens reachable from the bar, rail, sidebar or the phone's Menu sheet. */
enum class Destination(@StringRes val label: Int, @DrawableRes val icon: Int, val onPhoneBar: Boolean = false) {
    TODAY(R.string.nav_today, R.drawable.ic_today, onPhoneBar = true),
    INBOX(R.string.nav_inbox, R.drawable.ic_inbox, onPhoneBar = true),
    TASKS(R.string.nav_tasks, R.drawable.ic_tasks, onPhoneBar = true),
    NOTES(R.string.nav_notes, R.drawable.ic_notes, onPhoneBar = true),
    UPCOMING(R.string.nav_upcoming, R.drawable.ic_upcoming),
    PROJECTS(R.string.nav_projects, R.drawable.ic_projects),
    TREE(R.string.nav_tree, R.drawable.ic_tree),
    MAP(R.string.nav_map, R.drawable.ic_map, onPhoneBar = true),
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

        fun fromKey(key: String): Destination = entries.firstOrNull { it.name == key } ?: TODAY
    }
}

/** A page opened from another page: an item or a project. */
sealed interface DetailRoute {
    data class Item(val id: String) : DetailRoute

    data class Project(val id: String) : DetailRoute

    /** The Waiting to send list. */
    data object Queue : DetailRoute

    /** Written as text so it survives the process being recreated. */
    fun encode(): String = when (this) {
        is Item -> "item:$id"
        is Project -> "project:$id"
        Queue -> "queue"
    }

    companion object {
        fun decode(text: String): DetailRoute? = when {
            text.startsWith("item:") -> Item(text.removePrefix("item:"))
            text.startsWith("project:") -> Project(text.removePrefix("project:"))
            text == "queue" -> Queue
            else -> null
        }
    }
}
