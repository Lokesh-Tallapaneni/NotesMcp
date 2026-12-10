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
        group = groupOf(state["group"]),
        order = TaskOrder.entries.firstOrNull { it.wire == state["order"] } ?: TaskOrder.DEFAULT,
        mine = state["mine"] == "true",
        board = state["layout"] == BOARD_LAYOUT
    )

    /** A view with no group was saved by something that groups by project unless told otherwise (the web). */
    private fun groupOf(wire: String?): TaskGroup =
        if (wire == null) TaskGroup.PROJECT else TaskGroup.entries.firstOrNull { it.wire == wire } ?: TaskGroup.NONE

    /** The grouping is always stored, so "none" is a choice and not the same as "not set". */
    fun stateOf(query: TaskQuery): Map<String, String> = buildMap {
        put("tab", query.tab.wire)
        if (query.text.isNotBlank()) put("q", query.text.trim())
        if (query.showDone) put("showDone", "true")
        put("group", query.group.wire)
        if (query.order != TaskOrder.DEFAULT) put("order", query.order.wire)
        if (query.mine) put("mine", "true")
        if (query.board) put("layout", BOARD_LAYOUT)
    }

    private const val BOARD_LAYOUT = "board"
}
