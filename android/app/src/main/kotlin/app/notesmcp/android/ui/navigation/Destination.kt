package app.notesmcp.android.ui.navigation

import androidx.annotation.DrawableRes
import androidx.annotation.StringRes
import app.notesmcp.android.R
import app.notesmcp.android.core.settings.PhoneTabs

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

    /** The name the server uses for this screen as a bar tab (`today`, `review`, ...). */
    val wire: String get() = name.lowercase()

    companion object {
        const val MENU_KEY = "MENU"

        /** What can go on the phone bar, in the Menu's order (the server's `PHONE_TABS`); Search is a header icon. */
        val BAR_CHOICES = listOf(
            TODAY, INBOX, REVIEW, TASKS, NOTES, UPCOMING, PROJECTS, RECORDS, TREE, MAP, INSIGHTS, TAGS, ACTIVITY,
            AGENTS, SOURCES, ARCHIVE
        )

        /** The destination a bar tab's wire name (`today`, `review`, ...) names, or null for one this app lacks. */
        fun fromWire(wire: String): Destination? = BAR_CHOICES.firstOrNull { it.name.lowercase() == wire }

        /**
         * The phone bar: the [chosen] tabs (Today, Inbox, Tasks and Notes until others are picked) in the Menu's
         * order, then Menu (added by the shell). A tab this key may never open, or one a newer server named, is left
         * out; if none is left the default bar is drawn.
         */
        fun phoneBar(chosen: List<String> = PhoneTabs.DEFAULT, canAdmin: Boolean = true): List<Destination> {
            val picked = chosen.mapNotNull(::fromWire).filter { canAdmin || it !in ADMIN_ONLY }.toSet()
            return BAR_CHOICES.filter { it in picked }.ifEmpty { PhoneTabs.DEFAULT.mapNotNull(::fromWire) }
        }

        /** Pinned under the Menu's list so it is reachable without scrolling. */
        val MENU_PINNED = SETTINGS

        /** Screens whose data only an admin key may read (the server answers 403 to any other key). */
        val ADMIN_ONLY = setOf(AGENTS)

        /** Screens empty until something uses them, by the server's `pages_in_use` name; listed only after that. */
        private val SHOWN_ONCE_IN_USE = mapOf(REVIEW to "review", AGENTS to "agents", RECORDS to "records")

        /**
         * Whether [destination] is offered: not an admin screen for a key without admin scope, and not one of the
         * screens that hold nothing yet ([pagesInUse] null means the server has not said, so all show). The [open]
         * screen is always offered, so the one you are on never disappears from under you.
         */
        private fun offered(
            destination: Destination,
            canAdmin: Boolean,
            pagesInUse: Set<String>?,
            open: Destination?
        ): Boolean {
            if (!canAdmin && destination in ADMIN_ONLY) return false
            val page = SHOWN_ONCE_IN_USE[destination] ?: return true
            return destination == open || pagesInUse == null || page in pagesInUse
        }

        /** The screens a key may open: one without admin scope is not offered a screen that can never load. */
        fun reachable(
            canAdmin: Boolean,
            pagesInUse: Set<String>? = null,
            open: Destination? = null
        ): List<Destination> = entries.filter { offered(it, canAdmin, pagesInUse, open) }

        /** The Menu sheet: what is not on the [bar], grouped as the web sidebar groups it (Workspace, System). */
        fun menuGroups(
            canAdmin: Boolean = true,
            pagesInUse: Set<String>? = null,
            open: Destination? = null,
            bar: List<Destination> = phoneBar()
        ): List<MenuGroup> = listOf(
            MenuGroup(null, listOf(TODAY, INBOX, REVIEW, TASKS, NOTES, UPCOMING, SEARCH)),
            MenuGroup(R.string.nav_group_workspace, listOf(PROJECTS, RECORDS, TREE, MAP, INSIGHTS, TAGS)),
            MenuGroup(R.string.nav_group_system, listOf(ACTIVITY, AGENTS, SOURCES, ARCHIVE))
        ).map { group ->
            group.copy(
                destinations = group.destinations.filter { it !in bar && offered(it, canAdmin, pagesInUse, open) }
            )
        }

        fun fromKey(key: String): Destination = entries.firstOrNull { it.name == key } ?: TODAY

        /**
         * Where Back goes from a top-level screen with no page open: Today, the app's start, as a bottom-bar app's
         * Back returns to its start before leaving. Null on Today, where the system closes the app.
         */
        fun backFrom(destination: Destination): Destination? = TODAY.takeIf { destination != TODAY }

        /**
         * Screens where adding an item is not the natural action, so the + button is not drawn over them. Projects
         * and Tags have their own New button; a + there would add a task, a different kind.
         */
        val WITHOUT_ADD_BUTTON =
            setOf(REVIEW, SEARCH, RECORDS, PROJECTS, MAP, INSIGHTS, TAGS, SOURCES, SETTINGS, AGENTS, ACTIVITY, ARCHIVE)

        /** The kind the + button adds on [destination]: a note on Notes, otherwise whichever the sheet last offered. */
        fun addsAsTask(destination: Destination): Boolean? = if (destination == NOTES) false else null

        /** The project the + button adds a task to: the one whose page is open, else none. */
        fun addsToProject(detail: DetailRoute?): String? = (detail as? DetailRoute.Project)?.id

        /** Whether the + button belongs on [destination], or on [detail] when a page is open over it. */
        fun showsAddButton(destination: Destination, detail: DetailRoute?): Boolean = when (detail) {
            // A record type's list keeps it: there it adds a record of that type.
            is DetailRoute.Item, is DetailRoute.Attachment, is DetailRoute.Record,
            is DetailRoute.RecordForm, is DetailRoute.AgentChat, is DetailRoute.Conversations,
            is DetailRoute.AgentRun, is DetailRoute.Automation -> false
            null -> destination !in WITHOUT_ADD_BUTTON
            else -> true
        }
    }
}

/** A heading in the phone's Menu sheet (null for the first, unheaded group) and the screens under it. */
data class MenuGroup(@StringRes val title: Int?, val destinations: List<Destination>)
