package app.notesmcp.android.domain.format

import org.junit.Assert.assertEquals
import org.junit.Test

class AgentTagsTest {
    @Test
    fun aPickedAgentStaysTaggedOnlyWhileItsWholeTagIsThere() {
        // The same cases as the web's NM.hasTag test: the server's parse_mentions boundaries.
        val cases = mapOf(
            "@Ann please look" to true,
            "thanks @ann." to true,
            "(@Ann) and [@Ann]" to true,
            "@Anna please look" to false,
            "mail ann@Ann.example.com" to false,
            "@Ann_2 here" to false,
            "@Anné here" to false,
            "no tag at all" to false
        )
        cases.forEach { (body, kept) -> assertEquals(body, kept, AgentTags.has(body, "@Ann")) }
    }
}
