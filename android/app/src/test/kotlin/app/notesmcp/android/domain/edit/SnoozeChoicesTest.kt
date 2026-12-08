package app.notesmcp.android.domain.edit

import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Test

/** The same choices and times as the web's NM.snoozeChoices. */
class SnoozeChoicesTest {
    @Test
    fun `the choices match the cases the web is tested against`() {
        // fixtures/snooze_choices.json also drives the web's NM.snoozeChoices test.
        val text = checkNotNull(javaClass.classLoader?.getResource("snooze_choices.json")).readText()
        Json.parseToJsonElement(text).jsonObject.getValue("cases").jsonArray.forEach { element ->
            val case = element.jsonObject
            val now = Instant.parse(case.getValue("now").jsonPrimitive.content)
            val zone = ZoneId.of(case.getValue("zone").jsonPrimitive.content)
            val expected = case.getValue("choices").jsonArray.map {
                val choice = it.jsonObject
                choice.getValue("choice").jsonPrimitive.content to
                    Instant.parse(choice.getValue("until").jsonPrimitive.content)
            }
            val actual = SnoozeChoices.offered(now, zone).map {
                it.name.lowercase() to SnoozeChoices.at(it, now, zone).toInstant()
            }
            assertEquals("at $now in $zone", expected, actual)
        }
    }

    private val kolkata = ZoneId.of("Asia/Kolkata")

    // Saturday 14 November 2026, 10:00 in Kolkata.
    private val morning = Instant.parse("2026-11-14T04:30:00Z")

    // The same day, 16:45: 17:00 is only a quarter of an hour away.
    private val lateAfternoon = Instant.parse("2026-11-14T11:15:00Z")

    private fun until(choice: SnoozeChoice, now: Instant = morning, zone: ZoneId = kolkata) =
        SnoozeChoices.until(choice, now, zone)

    @Test
    fun `later today is 17 00`() {
        assertEquals("2026-11-14T17:00+05:30", until(SnoozeChoice.LATER_TODAY))
    }

    @Test
    fun `tomorrow and next week are half past eight in the morning`() {
        assertEquals("2026-11-15T08:30+05:30", until(SnoozeChoice.TOMORROW))
        assertEquals("2026-11-16T08:30+05:30", until(SnoozeChoice.NEXT_WEEK))
    }

    @Test
    fun `later today is offered only while 17 00 is more than half an hour away`() {
        assertEquals(SnoozeChoice.entries, SnoozeChoices.offered(morning, kolkata))
        assertEquals(
            listOf(SnoozeChoice.TOMORROW, SnoozeChoice.NEXT_WEEK),
            SnoozeChoices.offered(lateAfternoon, kolkata)
        )
    }

    @Test
    fun `next week on a monday is the monday after`() {
        val monday = Instant.parse("2026-11-16T04:30:00Z")
        assertEquals(LocalDate.of(2026, 11, 23), SnoozeChoices.day(SnoozeChoice.NEXT_WEEK, monday, kolkata))
    }

    @Test
    fun `the server's zone decides the day not the phone's`() {
        assertEquals("2026-11-15T08:30Z", until(SnoozeChoice.TOMORROW, zone = ZoneId.of("UTC")))
    }
}
