package app.notesmcp.android.domain.task

/** A named set of Tasks choices kept on the server, so the phone and the web show the same views. */
data class SavedView(val id: String, val name: String, val query: TaskQuery)

/** Converts between the server's saved-view state (string keys, only the set ones present) and a [TaskQuery]. */
object SavedViews {
    /** Unknown or missing values fall back to the defaults, so a view saved by a newer web app still opens. */
    fun queryOf(state: Map<String, String>): TaskQuery = TaskQuery(
        tab = TaskTab.entries.firstOrNull { it.wire == state["tab"] } ?: TaskTab.ALL_OPEN,
        text = state["q"].orEmpty(),
        showDone = state["showDone"] == "true",
        group = TaskGroup.entries.firstOrNull { it.wire == state["group"] } ?: TaskGroup.NONE,
        order = TaskOrder.entries.firstOrNull { it.wire == state["order"] } ?: TaskOrder.DEFAULT,
        mine = state["mine"] == "true"
    )

    /** Only choices that differ from the defaults are stored, as the web does. */
    fun stateOf(query: TaskQuery): Map<String, String> = buildMap {
        put("tab", query.tab.wire)
        if (query.text.isNotBlank()) put("q", query.text.trim())
        if (query.showDone) put("showDone", "true")
        if (query.group != TaskGroup.NONE) put("group", query.group.wire)
        if (query.order != TaskOrder.DEFAULT) put("order", query.order.wire)
        if (query.mine) put("mine", "true")
    }
}
