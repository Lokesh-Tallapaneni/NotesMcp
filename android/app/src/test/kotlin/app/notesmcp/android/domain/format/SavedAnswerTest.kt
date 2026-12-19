package app.notesmcp.android.domain.format

import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class SavedAnswerTest {
    @Test
    fun theTitleIsTheFirstLineThatSaysSomething() {
        assertEquals("Release steps", savedAnswerTitle("\n## Release **steps**\n\n1. Tag it", "Planner"))
        assertEquals("Tag it", savedAnswerTitle("1. Tag it", "Planner"))
        assertEquals("Answer from Planner", savedAnswerTitle("  \n", "Planner"))
    }

    @Test
    fun aLongFirstLineIsCut() {
        val title = savedAnswerTitle("word ".repeat(40), "Planner")
        assertTrue(title.endsWith("…") && title.length <= 121)
    }

    @Test
    fun theBodyKeepsTheAnswerAndSaysWhereItCameFrom() {
        val body = savedAnswerBody("Done.", "Planner", Instant.parse("2026-12-15T10:00:00Z"))
        assertEquals("Done.\n\n---\n*Saved from a conversation with Planner on 2026-12-15.*", body)
    }

    @Test
    fun aCutNeverSplitsAnEmojiInHalf() {
        assertEquals("a".repeat(119) + "…", savedAnswerTitle("a".repeat(119) + "\uD83D\uDE00 b", "Planner"))
        assertEquals("a".repeat(118) + "\uD83D\uDE00…", savedAnswerTitle("a".repeat(118) + "\uD83D\uDE00 b", "Planner"))
    }
}
