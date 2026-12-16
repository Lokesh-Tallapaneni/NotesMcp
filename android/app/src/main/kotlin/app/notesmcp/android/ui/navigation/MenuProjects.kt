package app.notesmcp.android.ui.navigation

/**
 * The sidebar's projects in the Menu (the starred ones, else the busiest), listed right under Projects as the web
 * sidebar lists them. An entry's key opens that project; it never names a screen.
 */
object MenuProjects {
    private const val PREFIX = "project:"

    fun key(projectId: String): String = PREFIX + projectId

    /** The project a Menu key opens, or null for a screen's key. */
    fun projectIdOf(key: String): String? = key.removePrefix(PREFIX).takeIf { key.startsWith(PREFIX) }

    /**
     * [entries] with [projects] after the Projects entry; with Projects on the bar ([first]), they lead the group.
     * A group without Projects is returned as it is.
     */
    fun <T> under(entries: List<T>, projects: List<T>, first: Boolean = false, isProjects: (T) -> Boolean): List<T> {
        val at = entries.indexOfFirst(isProjects)
        return when {
            at >= 0 -> entries.take(at + 1) + projects + entries.drop(at + 1)
            first -> projects + entries
            else -> entries
        }
    }
}
