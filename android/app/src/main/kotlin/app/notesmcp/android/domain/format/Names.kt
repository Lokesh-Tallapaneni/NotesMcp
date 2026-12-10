package app.notesmcp.android.domain.format

/** Stored names (record types and fields, often snake_case) as people read them; the same rule as the web's. */
object Names {
    /** "review_deal" reads "Review deal". */
    fun human(name: String): String = name.replace('_', ' ').replaceFirstChar { it.uppercase() }

    /** Inside a sentence ("New review deal"); a leading acronym ("CRM contact") keeps its capitals. */
    fun midSentence(name: String): String {
        val words = human(name)
        return if (words.length > 1 && words[1].isUpperCase()) words else words.replaceFirstChar { it.lowercase() }
    }
}
