package app.notesmcp.android.core.settings

/** The phone bar's tabs, chosen once for the web and the phone (`/settings/phone-tabs`), by their wire names. */
object PhoneTabs {
    const val MAX = 4
    val DEFAULT = listOf("today", "inbox", "tasks", "notes")

    /** A stored copy, or the default when nothing was kept yet. */
    fun parse(stored: String?): List<String> =
        stored?.split(',')?.filter { it.isNotBlank() }?.takeIf { it.isNotEmpty() } ?: DEFAULT

    fun format(tabs: List<String>): String = tabs.joinToString(",")
}
