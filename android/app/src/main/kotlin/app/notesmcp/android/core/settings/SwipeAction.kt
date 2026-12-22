package app.notesmcp.android.core.settings

/** What a swipe on a task row does. The two directions are chosen separately in Settings. */
enum class SwipeAction {
    NONE,
    COMPLETE,
    SNOOZE_TOMORROW,

    /** Moves the due date to tomorrow, keeping its time, so an overdue task stops being overdue. */
    DUE_TOMORROW,
    ARCHIVE;

    /** The next choice when the setting is tapped, wrapping around. */
    fun next(): SwipeAction = entries[(ordinal + 1) % entries.size]

    companion object {
        val DEFAULT_START = COMPLETE
        val DEFAULT_END = SNOOZE_TOMORROW

        /** A stored name back to a choice; anything unknown falls back so a bad value never breaks the lists. */
        fun parse(raw: String?, fallback: SwipeAction): SwipeAction = entries.firstOrNull { it.name == raw } ?: fallback
    }
}
