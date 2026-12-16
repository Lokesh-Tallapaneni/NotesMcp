package app.notesmcp.android.domain.format

import java.util.Locale

/** Agent tags ("@Name") in a chat message, read as the server's parse_mentions reads them; web: NM.hasTag. */
object AgentTags {
    /** Whether [text] holds [tag] whole: any case, after the start, a space or a bracket, and not before a letter,
     *  digit or _. */
    fun has(text: String, tag: String): Boolean {
        if (tag.isEmpty()) return false
        val body = text.lowercase(Locale.ROOT)
        val want = tag.lowercase(Locale.ROOT)
        var at = body.indexOf(want)
        while (at != -1) {
            val before = body.getOrNull(at - 1)
            val after = body.getOrNull(at + want.length)
            val starts = before == null || before.isWhitespace() || before == '(' || before == '['
            val ends = after == null || !(after.isLetterOrDigit() || after == '_')
            if (starts && ends) return true
            at = body.indexOf(want, at + 1)
        }
        return false
    }
}
