package app.notesmcp.android.domain.format

import org.junit.Assert.assertEquals
import org.junit.Test

class ChipColoursTest {
    @Test
    fun eachAgentGetsTheColourTheWebGivesIt() {
        // The same numbers as chipColours() in static/agentchats.js for these prefixes.
        assertEquals(
            mapOf("GrE7wgUf" to 5, "i6rnUgl5" to 1, "gQ97Kpfw" to 3),
            chipColours(listOf("GrE7wgUf", "i6rnUgl5", "gQ97Kpfw"))
        )
    }

    @Test
    fun twoAgentsInOneChatNeverShareAColour() {
        assertEquals(mapOf("aa" to 3, "ag" to 4), chipColours(listOf("aa", "ag")))
    }

    @Test
    fun moreAgentsThanColoursReuseThem() {
        val prefixes = (1..7).map { "p$it" }
        assertEquals((1..6).toSet(), chipColours(prefixes).values.toSet())
    }
}
