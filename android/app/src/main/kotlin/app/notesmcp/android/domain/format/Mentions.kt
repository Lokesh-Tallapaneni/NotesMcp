package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.Person
import java.util.Locale

/** An `@name` being typed at the end of a text: where its `@` is and what follows it. */
data class MentionTrigger(val start: Int, val query: String)

/** The stored mention `@[Name](person:id)` (the server's core/mentions.py), written and found while typing. */
object Mentions {
    private const val LONGEST_QUERY = 40
    private val TRAILING = Regex("(^|[\\s(])@([^@\\n]*)$")
    private val STORED = Regex("@\\[([^\\]\\n]+)]\\(person:[^)\\n]+\\)")

    /** The mention being typed at the end of [text], or null; `@[` is a finished mention, not a new one. */
    fun trailing(text: String): MentionTrigger? {
        val match = TRAILING.find(text) ?: return null
        val query = match.groupValues[2]
        val finished = query.startsWith("[") || query.any { it == ']' || it == ')' }
        if (finished || query.length > LONGEST_QUERY) return null
        return MentionTrigger(match.range.last - query.length, query)
    }

    /** True when [person] can be written as a token: a `]` in the name or a `)` in the id would end it early. */
    fun canMention(person: Person): Boolean = person.name.isNotBlank() &&
        person.id.isNotBlank() &&
        person.name.none { it == ']' || it == '\n' } &&
        person.id.none { it == ')' || it == '\n' }

    fun token(person: Person): String = "@[${person.name}](person:${person.id})"

    /** [text] with each stored mention shown as "@Name", as the web's NM.mentionNames does. */
    fun names(text: String): String = STORED.replace(text) { "@" + it.groupValues[1] }

    /** [text] with the trigger replaced by [person]'s token and a space, ready for more typing. */
    fun insert(text: String, trigger: MentionTrigger, person: Person): String =
        text.substring(0, trigger.start) + token(person) + " "

    /** The people a trigger offers: names or details containing the query, at most [limit]. */
    fun matches(people: List<Person>, query: String, limit: Int = 6): List<Person> {
        val q = query.trim().lowercase(Locale.ROOT)
        return people.filter { canMention(it) }
            .filter {
                q.isEmpty() ||
                    it.name.lowercase(Locale.ROOT).contains(q) ||
                    it.detail.orEmpty().lowercase(Locale.ROOT).contains(q)
            }
            .take(limit)
    }
}
