package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.NoteSummary
import java.util.Locale

/** Resolves `[[Title]]` against the notes saved on the phone, the same way a reader would: by plain title. */
object WikiLinks {
    // A heading starts right after its # ("Plan#Scope"), so "C# notes", "Title #12" and "repo#42 fix" stay whole.
    private val HEADING = Regex("(?<=\\S)#(?=[\\p{L}\\p{N}_])(?!\\p{N}+(?:\\s|$))")

    /** The title `[[Title#Heading]]` names and the heading in it, null without one (as the server reads it). */
    fun parts(target: String): Pair<String, String?> {
        val written = target.trim().replace(SPACES, " ")
        val hash = HEADING.find(written)?.range?.first ?: return written to null
        return written.substring(0, hash) to written.substring(hash + 1)
    }

    /** The item the server found for [title] in [linked] (lower-cased titles to ids), by an old title too. */
    fun linkedItem(title: String, linked: Map<String, String>): String? =
        linked[title.trim().replace(SPACES, " ").lowercase(Locale.ROOT)]

    private val SPACES = Regex("\\s+")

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
