package app.notesmcp.android.domain.format

import app.notesmcp.android.core.result.RecordRuleError

/** A record's rule breaks in words: each under the field it belongs to, and the rest said once. */
data class RecordBreaks(val byField: Map<String, String>, val loose: String?) {
    companion object {
        /** [fields] are the names that have a place of their own; "contacts[2]" and "address.city" go to theirs. */
        fun split(errors: List<RecordRuleError>, fields: Set<String>): RecordBreaks {
            val (known, rest) = errors.partition { fieldOf(it) in fields }
            return RecordBreaks(
                known.groupBy(::fieldOf).mapValues { (_, broken) -> sentences(broken) },
                sentences(rest).ifEmpty { null }
            )
        }

        private fun fieldOf(error: RecordRuleError) = error.path.split('.', '[').first()

        private fun sentences(errors: List<RecordRuleError>) = errors.joinToString(" ") { RecordSentences.say(it) }
    }
}
