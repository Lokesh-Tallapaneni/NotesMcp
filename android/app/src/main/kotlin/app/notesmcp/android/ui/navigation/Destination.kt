package app.notesmcp.android.ui.navigation

import androidx.annotation.DrawableRes
import androidx.annotation.StringRes
import app.notesmcp.android.R

/** The top-level screens reachable from the bar, rail, sidebar or the phone's Menu sheet. */
enum class Destination(@StringRes val label: Int, @DrawableRes val icon: Int) {
    TODAY(R.string.nav_today, R.drawable.ic_today),
    INBOX(R.string.nav_inbox, R.drawable.ic_inbox),
    REVIEW(R.string.nav_review, R.drawable.ic_review),
    TASKS(R.string.nav_tasks, R.drawable.ic_tasks),
    NOTES(R.string.nav_notes, R.drawable.ic_notes),
    UPCOMING(R.string.nav_upcoming, R.drawable.ic_upcoming),
    PROJECTS(R.string.nav_projects, R.drawable.ic_projects),
    TREE(R.string.nav_tree, R.drawable.ic_tree),
    RECORDS(R.string.nav_records, R.drawable.ic_records),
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

        /** Screens whose data only an admin key may read (the server answers 403 to any other key). */
        val ADMIN_ONLY = setOf(AGENTS)

        /** The screens a key may open: one without admin scope is not offered a screen that can never load. */
        fun reachable(canAdmin: Boolean): List<Destination> = entries.filter { canAdmin || it !in ADMIN_ONLY }

        /** The Menu sheet: what is not on the bar, grouped as the web sidebar groups it (Workspace, System). */
        fun menuGroups(canAdmin: Boolean = true): List<MenuGroup> = listOf(
            MenuGroup(null, listOf(REVIEW, UPCOMING, SEARCH)),
            MenuGroup(R.string.nav_group_workspace, listOf(PROJECTS, RECORDS, TREE, MAP, INSIGHTS, TAGS)),
            MenuGroup(R.string.nav_group_system, listOf(ACTIVITY, AGENTS, SOURCES, ARCHIVE))
        ).map { group -> group.copy(destinations = group.destinations.filter { canAdmin || it !in ADMIN_ONLY }) }

        fun fromKey(key: String): Destination = entries.firstOrNull { it.name == key } ?: TODAY

        /** Screens where adding an item is not the natural action, so the + button is not drawn over them. */
        val WITHOUT_ADD_BUTTON =
            setOf(REVIEW, SEARCH, RECORDS, MAP, INSIGHTS, SOURCES, SETTINGS, AGENTS, ACTIVITY, ARCHIVE)

        /** The kind the + button adds on [destination]: a note on Notes, otherwise whichever the sheet last offered. */
        fun addsAsTask(destination: Destination): Boolean? = if (destination == NOTES) false else null

        /** Whether the + button belongs on [destination], or on [detail] when a page is open over it. */
        fun showsAddButton(destination: Destination, detail: DetailRoute?): Boolean = when (detail) {
            is DetailRoute.Item, is DetailRoute.Attachment, is DetailRoute.Record, is DetailRoute.RecordType,
            is DetailRoute.RecordForm, is DetailRoute.AgentTurns -> false
            null -> destination !in WITHOUT_ADD_BUTTON
            else -> true
        }
    }
}

/** A heading in the phone's Menu sheet (null for the first, unheaded group) and the screens under it. */
data class MenuGroup(@StringRes val title: Int?, val destinations: List<Destination>)
