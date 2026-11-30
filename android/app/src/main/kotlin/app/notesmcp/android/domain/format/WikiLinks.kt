package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.NoteSummary

/** Resolves `[[Title]]` against the notes saved on the phone, the same way a reader would: by plain title. */
object WikiLinks {
    /** The id of the note titled [title]: an exact match first, then one that differs only in case; else null. */
    fun resolve(title: String, notes: List<NoteSummary>): String? {
        val wanted = title.trim()
        if (wanted.isEmpty()) return null
        val titled = notes.map { it to Markdown.plainTitle(it.title) }
        return (
            titled.firstOrNull { it.second == wanted }
                ?: titled.firstOrNull { it.second.equals(wanted, ignoreCase = true) }
            )
            ?.first?.id
    }
}
