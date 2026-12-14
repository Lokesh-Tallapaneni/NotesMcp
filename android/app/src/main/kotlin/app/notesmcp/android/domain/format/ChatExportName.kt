package app.notesmcp.android.domain.format

import java.time.LocalDate

/** "chat-launch-plan-2026-12-15.md", the name the server gives the same export. */
fun chatExportName(title: String, day: LocalDate): String {
    val slug = title.lowercase().replace(Regex("[^a-z0-9]+"), "-").trim('-').take(SLUG_MAX).trimEnd('-')
    return "chat-${slug.ifEmpty { "chat" }}-$day.md"
}

private const val SLUG_MAX = 40
