package app.notesmcp.android.domain.format

import java.time.Instant

private const val TITLE_CHARS = 120

// A heading, quote or list marker at the start of a markdown line is not part of what it says.
private val BLOCK_MARK = Regex("^\\s*(#{1,6}\\s+|>\\s*|[-*+]\\s+|\\d+[.)]\\s+)")

/** The title of an answer kept as a note or task: its first line that says something, as the web names it. */
fun savedAnswerTitle(body: String, author: String): String {
    val line = body.lineSequence()
        .map { Markdown.plainTitle(it.replace(BLOCK_MARK, "")) }
        .firstOrNull { it.isNotEmpty() }
        ?: return "Answer from $author"
    return if (line.length > TITLE_CHARS) line.take(TITLE_CHARS).trimEnd() + "…" else line
}

/** The answer itself, then where it came from, so the note still makes sense away from the chat. */
fun savedAnswerBody(body: String, author: String, at: Instant): String =
    "$body\n\n---\n*Saved from a chat with $author on ${at.toString().take(DATE_CHARS)}.*"

private const val DATE_CHARS = 10
