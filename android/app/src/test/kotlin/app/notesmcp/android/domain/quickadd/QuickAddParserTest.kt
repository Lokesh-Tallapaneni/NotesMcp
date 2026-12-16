package app.notesmcp.android.domain.quickadd

import app.notesmcp.android.domain.model.Priority
import java.time.LocalDate
import java.time.LocalTime
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class QuickAddParserTest {
    // 2026-11-13 is a Friday.
    private val today = LocalDate.of(2026, 11, 13)

    private fun parse(text: String) = QuickAddParser.parse(text, today)

    @Test
    fun `plain text is all title`() {
        val result = parse("Buy milk")
        assertEquals("Buy milk", result.title)
        assertTrue(result.tags.isEmpty())
        assertNull(result.due)
        assertNull(result.priority)
        assertTrue(result.recognised.isEmpty())
    }

    @Test
    fun `tag due and priority are taken out of the title`() {
        val result = parse("Call Sam mon #payments !high")
        assertEquals("Call Sam", result.title)
        assertEquals(listOf("payments"), result.tags)
        assertEquals(LocalDate.of(2026, 11, 16), result.due)
        assertEquals(Priority.HIGH, result.priority)
        assertEquals(
            listOf(Recognised.Kind.DUE, Recognised.Kind.TAG, Recognised.Kind.PRIORITY),
            result.recognised.map { it.kind }
        )
    }

    @Test
    fun `a repeat phrase is taken out of the title as the web reads it`() {
        val result = parse("first write today #first !high every week")
        assertEquals("first write", result.title)
        assertEquals("every week", result.repeat)
        assertEquals(
            listOf(Recognised.Kind.DUE, Recognised.Kind.TAG, Recognised.Kind.PRIORITY, Recognised.Kind.REPEAT),
            result.recognised.map { it.kind }
        )
    }

    @Test
    fun `every repeat form the web knows`() {
        mapOf(
            "Water plants every day" to "every day",
            "Standup Every Weekday" to "every weekday",
            "Pay rent every month" to "every month",
            "Renew every year" to "every year",
            "Bins every other week" to "every other week",
            "Review every 2  weeks" to "every 2 weeks",
            "Backup every 3 days" to "every 3 days"
        ).forEach { (text, phrase) -> assertEquals(text, phrase, parse(text).repeat) }
    }

    @Test
    fun `words that are not a repeat stay in the title`() {
        val notRepeats = listOf(
            "every one of them",
            "every 2 week",
            "every other weekday",
            "every",
            "every 0 days",
            "every 400 days"
        )
        notRepeats.forEach { text ->
            val result = parse(text)
            assertNull(text, result.repeat)
            assertEquals(text, result.title)
        }
    }

    @Test
    fun `an escaped every is plain text and the first repeat wins`() {
        assertNull(parse("\\every week").repeat)
        val result = parse("every day and every week")
        assertEquals("every day", result.repeat)
        assertEquals("and every week", result.title)
    }

    @Test
    fun `today tomorrow and iso dates`() {
        assertEquals(today, parse("a today").due)
        assertEquals(today.plusDays(1), parse("a tomorrow").due)
        assertEquals(LocalDate.of(2026, 12, 25), parse("a 2026-12-25").due)
    }

    @Test
    fun `a weekday means the next one and a friday on a friday means next week`() {
        assertEquals(LocalDate.of(2026, 11, 20), parse("a fri").due)
        assertEquals(LocalDate.of(2026, 11, 14), parse("a sat").due)
        assertEquals(LocalDate.of(2026, 11, 17), parse("a tuesday").due)
    }

    @Test
    fun `next week is the coming monday`() {
        val result = parse("Plan next week")
        assertEquals("Plan", result.title)
        assertEquals(LocalDate.of(2026, 11, 16), result.due)
        assertEquals("next week", result.recognised.single().text)
    }

    @Test
    fun `the first date wins and later ones stay in the title`() {
        val result = parse("Move fri to sat")
        assertEquals(LocalDate.of(2026, 11, 20), result.due)
        assertEquals("Move to sat", result.title)
    }

    @Test
    fun `an impossible iso date stays in the title`() {
        val result = parse("Pay 2026-13-45")
        assertNull(result.due)
        assertEquals("Pay 2026-13-45", result.title)
    }

    @Test
    fun `priorities by name and the first one wins`() {
        assertEquals(Priority.URGENT, parse("x !urgent").priority)
        assertEquals(Priority.MEDIUM, parse("x !med").priority)
        assertEquals(Priority.LOW, parse("x !LOW").priority)
        val two = parse("x !low !high")
        assertEquals(Priority.LOW, two.priority)
        assertEquals("x !high", two.title)
    }

    @Test
    fun `an unknown priority word stays in the title`() {
        val result = parse("Wow !amazing")
        assertNull(result.priority)
        assertEquals("Wow !amazing", result.title)
    }

    @Test
    fun `tags are not repeated and keep their case`() {
        val result = parse("x #Home #home #errands")
        assertEquals(listOf("Home", "errands"), result.tags)
    }

    @Test
    fun `a lone hash or a hash inside a word is not a tag`() {
        assertEquals("x # y a#b", parse("x # y a#b").title)
        assertTrue(parse("x # y a#b").tags.isEmpty())
    }

    @Test
    fun `extra spaces and blank input`() {
        assertEquals("a b", parse("  a    b  ").title)
        assertEquals("", parse("   ").title)
        assertEquals("", parse("").title)
    }

    @Test
    fun `text that is only recognised words leaves an empty title`() {
        val result = parse("#a fri")
        assertEquals("", result.title)
        assertEquals(listOf("a"), result.tags)
    }

    @Test
    fun `a backslash keeps a word as plain text`() {
        val result = parse("Call \\fri \\#notatag !high")
        assertEquals("Call fri #notatag", result.title)
        assertNull(result.due)
        assertTrue(result.tags.isEmpty())
        assertEquals(Priority.HIGH, result.priority)
    }

    // C24: the same words the web's quick add reads.
    @Test
    fun `a bare time after a day is read as the time of day`() {
        val result = parse("Call Sam tomorrow 4pm")
        assertEquals("Call Sam", result.title)
        assertEquals(LocalDate.of(2026, 11, 14), result.due)
        assertEquals(LocalTime.of(16, 0), result.dueTime)
        assertEquals(listOf(Recognised("tomorrow 4pm", Recognised.Kind.DUE)), result.recognised)
    }

    @Test
    fun `at and a 24 hour time after a day are read too`() {
        val result = parse("Call Sam mon at 16:30")
        assertEquals("Call Sam", result.title)
        assertEquals(LocalDate.of(2026, 11, 16), result.due)
        assertEquals(LocalTime.of(16, 30), result.dueTime)
    }

    @Test
    fun `a time on its own is today or tomorrow once it has passed`() {
        val later = QuickAddParser.parse("Call Sam at 4pm", today, now = LocalTime.of(9, 0))
        assertEquals("Call Sam", later.title)
        assertEquals(today, later.due)
        assertEquals(LocalTime.of(16, 0), later.dueTime)
        val passed = QuickAddParser.parse("Call Sam 9:30 am", today, now = LocalTime.of(17, 0))
        assertEquals("Call Sam", passed.title)
        assertEquals(today.plusDays(1), passed.due)
        assertEquals(LocalTime.of(9, 30), passed.dueTime)
    }

    @Test
    fun `a time before the day still takes the day`() {
        val result = QuickAddParser.parse("4pm fri Call Sam", today, now = LocalTime.of(9, 0))
        assertEquals("Call Sam", result.title)
        assertEquals(LocalDate.of(2026, 11, 20), result.due)
        assertEquals(LocalTime.of(16, 0), result.dueTime)
    }

    @Test
    fun `numbers that are not times stay in the title`() {
        listOf("Read John 3:16", "Buy 4 apples", "Room 13pm").forEach {
            val result = QuickAddParser.parse(it, today, now = LocalTime.of(9, 0))
            assertEquals(it, result.title)
            assertNull(result.dueTime)
        }
    }

    @Test
    fun `p1 to p4 set the priority`() {
        val levels = listOf("p1", "P2", "p3", "p4").map { parse("Pay rent $it").priority }
        assertEquals(listOf(Priority.URGENT, Priority.HIGH, Priority.MEDIUM, Priority.LOW), levels)
        assertEquals("Pay rent", parse("Pay rent p1").title)
        assertEquals("Pay rent p5", parse("Pay rent p5").title)
        assertEquals(listOf(Recognised("p1", Recognised.Kind.PRIORITY)), parse("Pay rent p1").recognised)
    }

    @Test
    fun `a project word is lifted out when it names a project`() {
        val known = setOf("home", "garden plans")
        val find = { word: String -> word.lowercase() in known }
        val home = QuickAddParser.parse("Call Sam project:Home", today, findProject = find)
        assertEquals("Call Sam", home.title)
        assertEquals("Home", home.projectWord)
        assertEquals(listOf(Recognised("project:Home", Recognised.Kind.PROJECT)), home.recognised)
        val quoted = QuickAddParser.parse("Dig beds project:\"Garden plans\" fri", today, findProject = find)
        assertEquals("Dig beds", quoted.title)
        assertEquals("Garden plans", quoted.projectWord)
        val unknown = QuickAddParser.parse("Call Sam project:Nowhere", today, findProject = find)
        assertEquals("Call Sam project:Nowhere", unknown.title)
        assertNull(unknown.projectWord)
        assertEquals("Call Sam project:Home", parse("Call Sam project:Home").title)
    }

    @Test
    fun `a marked time in two words takes both words out of the title`() {
        val result = parse("Call !9:30 pm")
        assertEquals("Call", result.title)
        assertEquals(LocalTime.of(21, 30), result.dueTime)
    }
}
