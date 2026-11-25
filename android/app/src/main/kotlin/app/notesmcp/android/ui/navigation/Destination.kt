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

        /** The choices for the phone bar's third place; Upcoming unless the person pinned another. */
        val THIRD_TAB_CHOICES = listOf(UPCOMING, TASKS, NOTES, MAP)
        val DEFAULT_THIRD_TAB = UPCOMING

        /** The phone bar: Today, Inbox, a third place, Search, then Menu (added by the shell). */
        fun phoneBar(third: Destination): List<Destination> = listOf(TODAY, INBOX, third, SEARCH)

        /** A stored name for the third place; anything that is not a listed choice gives the default. */
        fun thirdTabOf(raw: String?): Destination =
            THIRD_TAB_CHOICES.firstOrNull { it.name == raw } ?: DEFAULT_THIRD_TAB

        fun fromKey(key: String): Destination = entries.firstOrNull { it.name == key } ?: TODAY

        /** Screens where adding an item is not the natural action, so the + button is not drawn over them. */
        val WITHOUT_ADD_BUTTON = setOf(SEARCH, MAP, INSIGHTS, SOURCES, SETTINGS, AGENTS, ACTIVITY, ARCHIVE)

        /** Whether the + button belongs on [destination], or on [detail] when a page is open over it. */
        fun showsAddButton(destination: Destination, detail: DetailRoute?): Boolean = when (detail) {
            is DetailRoute.Item -> false
            null -> destination !in WITHOUT_ADD_BUTTON
            else -> true
        }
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
