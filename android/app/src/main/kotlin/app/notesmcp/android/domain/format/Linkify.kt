package app.notesmcp.android.domain.format

/** The web addresses in plain text (a comment), with the web's rule (`NM.linkify`): http and https only. */
object Linkify {
    private val ADDRESS = Regex("https?://[^\\s<>\"']+", RegexOption.IGNORE_CASE)

    // Closing punctuation after an address belongs to the sentence ("see https://a.example.").
    private val TRAILING = Regex("[.,;:!?)\\]]+$")

    fun ranges(text: String): List<IntRange> = ADDRESS.findAll(text).mapNotNull { match ->
        val address = match.value.replace(TRAILING, "")
        val start = match.range.first
        if (address.substringAfter("://").isEmpty()) null else start until start + address.length
    }.toList()
}
