package app.notesmcp.android.domain.format

import app.notesmcp.android.core.result.RecordRuleError

/** One plain sentence per rule a record write broke; the web's Records pages say the same words. */
object RecordSentences {
    private val indexSuffix = Regex("""\[\d+]""")
    private const val RECORD = "record"
    private const val VOWELS = "aeiou"

    /** Said once before a record with empty required fields is sent; a second Save sends it as it is. */
    /** The same words as the web form when the record changed elsewhere after the form opened. */
    const val STALE_FORM = "This record changed somewhere else since you opened it. Your edit was not saved; " +
        "close the form and open it again to see the latest."

    const val MISSING_REQUIRED = "Some required fields are empty. Fill them in, or save again to send it as it is."

    /** A required field left empty, in the same words the server's rejection gets. */
    fun required(field: String): String = say(RecordRuleError(field, "required", null, null, emptyList()))

    /** What each rule says, with the field's name and the rule's expected value filled in. */
    private val templates: Map<String, (who: String, error: RecordRuleError) -> String> = mapOf(
        "required" to { who, _ -> "$who is required." },
        "type" to { who, e -> "$who must be ${withArticle(e.expected.orEmpty())}." },
        "one_of" to { who, e -> "$who must be one of: ${e.options.joinToString(", ")}." },
        "minimum" to { who, e -> "$who must be at least ${e.expected}." },
        "maximum" to { who, e -> "$who must be at most ${e.expected}." },
        "min_length" to { who, e -> "$who needs at least ${count(e.expected, "character")}." },
        "max_length" to { who, e -> "$who can have at most ${count(e.expected, "character")}." },
        "pattern" to { who, _ -> "$who is not in the expected format." },
        "min_items" to { who, e -> "$who needs at least ${count(e.expected, "item")}." },
        "max_items" to { who, e -> "$who can have at most ${count(e.expected, "item")}." },
        "unknown_field" to { who, _ -> "$who is not a field of this type." },
        "reference_not_found" to { who, _ -> "$who points at a record that does not exist." },
        "reference_wrong_type" to { who, e -> "$who must point at a ${e.expected} record." },
        "too_large" to { _, e -> "That record is too big (${e.expected})." },
        "datetime" to { who, _ -> "$who must be a real date and time, such as 2026-12-09 09:30 or “fri 3pm”." },
        "url" to { who, _ -> "$who must be a web address starting with http:// or https://." },
        "email" to { who, _ -> "$who must be an email address, such as name@example.com." },
        "money" to { who, _ -> "$who must be an amount such as 12.50." },
        "currency" to { who, e -> "$who must use ${e.expected}." },
        "precision" to { who, e -> "$who can show ${e.expected} decimals." },
        "invalid_attribute" to { who, e -> "$who cannot have that setting: ${e.expected}." },
        "filter_needs_currency" to { who, _ -> "$who can be filtered or sorted only with one fixed currency." }
    )

    fun say(error: RecordRuleError): String {
        val who = human(error.path.replace(indexSuffix, "").replace('.', ' ').ifBlank { RECORD })
        return templates[error.rule]?.invoke(who, error) ?: unknownRule(who, error)
    }

    private fun unknownRule(who: String, error: RecordRuleError): String {
        val expected = error.expected?.takeIf { it.isNotEmpty() }?.let { " (expected $it)" }.orEmpty()
        return "$who: ${error.rule}$expected."
    }

    private fun human(name: String): String = name.replace('_', ' ').replaceFirstChar { it.uppercase() }

    /** "number" reads "a number" and "integer" reads "an integer"; a value that already has its article is kept. */
    private fun withArticle(type: String): String = when {
        type == "a value" -> type
        type.firstOrNull()?.let { it in VOWELS } == true -> "an $type"
        else -> "a $type"
    }

    /** "1 character", "3 characters": a rule's limit with its noun in the right number. */
    private fun count(limit: String?, noun: String): String =
        "$limit $noun" + if (limit?.toDoubleOrNull() == 1.0) "" else "s"
}
