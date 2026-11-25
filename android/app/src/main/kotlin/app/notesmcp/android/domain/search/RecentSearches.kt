package app.notesmcp.android.domain.search

/** The searches kept for the empty Search screen: newest first, no repeats, at most [MAX]. */
object RecentSearches {
    const val MAX = 5

    /** [recent] with [query] put first; a blank query changes nothing, a repeat (any case) moves to the front. */
    fun add(recent: List<String>, query: String): List<String> {
        val text = query.trim()
        if (text.isEmpty()) return recent
        return (listOf(text) + recent.filterNot { it.equals(text, ignoreCase = true) }).take(MAX)
    }
}
