package app.notesmcp.android.domain.widget

import app.notesmcp.android.domain.model.TodayContent

const val WIDGET_MAX_ROWS = 4

/** What the home-screen widget shows: how many tasks need action now and the first few titles. */
data class WidgetState(val count: Int, val titles: List<String>, val hidden: Boolean)

/**
 * The widget sits on a screen anyone can see, so while the app is locked it shows only the count, never titles
 * (the same rule as the reminder notification's lock-screen version).
 */
fun widgetState(content: TodayContent?, locked: Boolean, max: Int = WIDGET_MAX_ROWS): WidgetState {
    val rows = content?.actNow.orEmpty()
    return WidgetState(
        count = content?.actNowCount ?: 0,
        titles = if (locked) emptyList() else rows.take(max).map { it.title },
        hidden = locked && rows.isNotEmpty()
    )
}
