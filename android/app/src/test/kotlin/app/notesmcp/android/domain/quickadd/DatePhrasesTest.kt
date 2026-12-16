package app.notesmcp.android.domain.quickadd

import java.time.LocalDate
import java.time.LocalTime
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** The round 4 contract's phrase table (section 4), word for word; the web tests the same table. */
class DatePhrasesTest {
    private val today = LocalDate.of(2026, 11, 26) // a Thursday

    private fun due(text: String) = QuickAddParser.parse(text, today).due

    private val table = listOf(
        "today" to "2026-11-26",
        "tomorrow" to "2026-11-27",
        "fri" to "2026-11-27",
        "friday" to "2026-11-27",
        "thu" to "2026-12-03",
        "this thu" to "2026-12-03",
        "next fri" to "2026-11-27",
        "dec 4" to "2026-12-04",
        "december 4th" to "2026-12-04",
        "nov 26" to "2026-11-26",
        "4 dec" to "2026-12-04",
        "4th december" to "2026-12-04",
        "4th of dec" to "2026-12-04",
        "dec 4 2027" to "2027-12-04",
        "december 4th, 2027" to "2027-12-04",
        "4 dec 2027" to "2027-12-04",
        "in 3 days" to "2026-11-29",
        "in 2 weeks" to "2026-12-10",
        "2026-12-01" to "2026-12-01",
        "sept 3" to "2027-09-03",
        "Nov 25" to "2027-11-25"
    )

    @Test
    fun `every phrase in the contract table means its day and leaves no title`() {
        table.forEach { (text, day) ->
            val parsed = QuickAddParser.parse(text, today)
            assertEquals(text, LocalDate.parse(day), parsed.due)
            assertEquals(text, "", parsed.title)
        }
    }

    @Test
    fun `phrases inside a title are taken out and the rest stays`() {
        val parsed = QuickAddParser.parse("Pay rent dec 4 #home", today)
        assertEquals("Pay rent", parsed.title)
        assertEquals(LocalDate.of(2026, 12, 4), parsed.due)
        assertEquals("dec 4", parsed.recognised.first { it.kind == Recognised.Kind.DUE }.text)
    }

    @Test
    fun `unsupported forms stay in the title`() {
        listOf("5/1", "end of month", "this weekend", "feb 30", "dec", "4", "in days").forEach {
            assertNull(it, due(it))
        }
        assertEquals("Buy 4 apples", QuickAddParser.parse("Buy 4 apples", today).title)
    }

    @Test
    fun `a time follows with or without an exclamation mark in capture and in date fields`() {
        val capture = QuickAddParser.parse("Call Sam dec 4 !3pm", today)
        assertEquals(LocalTime.of(15, 0), capture.dueTime)
        assertEquals("Call Sam", capture.title)
        // C24: capture reads "3pm" after a day too, as the web does.
        assertEquals(LocalTime.of(15, 0), QuickAddParser.parse("dec 4 3pm", today).dueTime)
        val field = app.notesmcp.android.domain.edit.PickDate.whenOf("dec 4 3pm", today, java.time.LocalTime.NOON)
        assertEquals(LocalTime.of(15, 0), field?.time)
        assertEquals(LocalTime.of(9, 30), DatePhrases.timeOf("9:30am"))
        assertNull(DatePhrases.timeOf("25:00"))
    }

    /** The web's capture table (tests/core/test_date_phrases.py), row for row: typed, title left, phrase, day. */
    private val webTable = listOf(
        listOf("Pay rent tomorrow", "Pay rent", "tomorrow", "2026-11-27"),
        listOf("Call Sam fri", "Call Sam", "fri", "2026-11-27"),
        listOf("Call Sam next fri", "Call Sam", "next fri", "2026-11-27"),
        listOf("Standup this thursday", "Standup", "this thursday", "2026-12-03"),
        listOf("Renew passport dec 4", "Renew passport", "dec 4", "2026-12-04"),
        listOf("Renew passport 4 dec", "Renew passport", "4 dec", "2026-12-04"),
        listOf("Renew passport december 4th", "Renew passport", "december 4th", "2026-12-04"),
        listOf("Renew passport 4th of december", "Renew passport", "4th of december", "2026-12-04"),
        listOf("Renew passport dec 4 2027", "Renew passport", "dec 4 2027", "2027-12-04"),
        listOf("Renew passport 4 dec 2027", "Renew passport", "4 dec 2027", "2027-12-04"),
        listOf("Trip jan 5", "Trip", "jan 5", "2027-01-05"),
        listOf("Review nov 26", "Review", "nov 26", "2026-11-26"),
        listOf("Follow up in 3 days", "Follow up", "in 3 days", "2026-11-29"),
        listOf("Follow up in 2 weeks", "Follow up", "in 2 weeks", "2026-12-10")
    )

    @Test
    fun `the web capture table lifts the same phrase to the same day`() {
        webTable.forEach { (typed, title, phrase, day) ->
            val parsed = QuickAddParser.parse(typed, today)
            assertEquals(typed, title, parsed.title)
            assertEquals(typed, phrase, parsed.recognised.single { it.kind == Recognised.Kind.DUE }.text)
            assertEquals(typed, LocalDate.parse(day), parsed.due)
        }
        listOf("Ship 5/1", "Plan this weekend", "Close end of month", "May the force").forEach {
            assertNull(it, QuickAddParser.parse(it, today).due)
        }
    }
}
