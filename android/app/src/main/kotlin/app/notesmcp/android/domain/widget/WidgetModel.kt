package app.notesmcp.android.domain.widget

import app.notesmcp.android.domain.model.TodayContent

const val WIDGET_MAX_ROWS = 4

/** What the home-screen widget shows: how many tasks need action now and the first few titles. */
data class WidgetState(val count: Int, val titles: List<String>, val hidden: Boolean, val signedOut: Boolean = false) {
    /** Tasks counted but not listed, said as "+N more" under the titles. */
    val more: Int get() = if (hidden) 0 else (count - titles.size).coerceAtLeast(0)
}

/**
 * How many titles a widget [heightDp] tall lists: [chromeDp] goes to the header and padding, each line takes [lineDp],
 * and when [count] does not all fit the last line is kept for "+N more". At least one title is listed.
 */
fun titlesThatFit(heightDp: Float, chromeDp: Float, lineDp: Float, count: Int): Int {
    val lines = ((heightDp - chromeDp) / lineDp).toInt().coerceAtLeast(1)
    return if (count <= lines) count else (lines - 1).coerceAtLeast(1)
}

/**
 * The widget sits on a screen anyone can see, so while the app is locked it shows only the count, never titles
 * (the same rule as the reminder notification's lock-screen version).
 */
fun widgetState(
    content: TodayContent?,
    locked: Boolean,
    signedIn: Boolean = true,
    max: Int = WIDGET_MAX_ROWS
): WidgetState {
    // Signed out, the phone's copy says nothing about today: "Nothing due" would read as all clear.
    if (!signedIn) return WidgetState(0, emptyList(), hidden = false, signedOut = true)
    val rows = content?.actNow.orEmpty()
    return WidgetState(
        count = content?.actNowCount ?: 0,
        titles = if (locked) emptyList() else rows.take(max).map { it.title },
        hidden = locked && rows.isNotEmpty()
    )
}
