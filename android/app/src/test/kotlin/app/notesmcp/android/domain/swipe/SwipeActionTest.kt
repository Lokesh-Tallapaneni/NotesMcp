package app.notesmcp.android.domain.swipe

import app.notesmcp.android.core.settings.SwipeAction
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.edit.inverse
import java.time.Instant
import java.time.ZoneId
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SwipeActionTest {
    private val now = Instant.parse("2026-11-25T10:00:00Z")
    private val zone = ZoneId.of("Asia/Kolkata")

    @Test
    fun `each choice maps to the change it names`() {
        assertNull(SwipeAction.NONE.toItemAction(now, zone))
        assertEquals(ItemAction.Complete(), SwipeAction.COMPLETE.toItemAction(now, zone))
        assertEquals(ItemAction.Archive, SwipeAction.ARCHIVE.toItemAction(now, zone))
    }

    @Test
    fun `snooze until tomorrow is a morning in the server day after now`() {
        val action = SwipeAction.SNOOZE_TOMORROW.toItemAction(now, zone) as ItemAction.Snooze
        val until = java.time.OffsetDateTime.parse(action.until)
        assertTrue(until.toInstant().isAfter(now))
        assertEquals(26, until.dayOfMonth)
    }

    @Test
    fun `due tomorrow moves the day in the server zone and keeps the time of day`() {
        // Due 2 days ago at 15:30 in Kolkata (10:00 UTC); now is 15:30 on the 25th there.
        val action = SwipeAction.DUE_TOMORROW.toItemAction(now, zone, "2026-11-23T15:30:00+05:30") as ItemAction.SetDue
        assertEquals("2026-11-26T15:30:00+05:30", action.due)
        assertEquals(ItemAction.SetDue("2026-11-23T15:30:00+05:30"), action.inverse())
    }

    @Test
    fun `due tomorrow on a task without a date is undone by clearing it`() {
        val action = SwipeAction.DUE_TOMORROW.toItemAction(now, zone) as ItemAction.SetDue
        assertEquals(26, java.time.OffsetDateTime.parse(action.due).dayOfMonth)
        assertEquals(ItemAction.ClearDue, action.inverse())
    }

    @Test
    fun `next cycles through every choice and wraps`() {
        var current = SwipeAction.NONE
        val seen = mutableListOf<SwipeAction>()
        repeat(SwipeAction.entries.size) {
            current = current.next()
            seen += current
        }
        assertEquals(SwipeAction.entries.toSet(), seen.toSet())
        assertEquals(SwipeAction.NONE, current)
    }

    @Test
    fun `a stored name is read back and a bad one falls back`() {
        assertEquals(SwipeAction.ARCHIVE, SwipeAction.parse("ARCHIVE", SwipeAction.COMPLETE))
        assertEquals(SwipeAction.COMPLETE, SwipeAction.parse("???", SwipeAction.COMPLETE))
        assertEquals(SwipeAction.SNOOZE_TOMORROW, SwipeAction.parse(null, SwipeAction.SNOOZE_TOMORROW))
    }

    @Test
    fun `every swipe action that changes something can be undone`() {
        SwipeAction.entries.filter { it != SwipeAction.NONE }.forEach { choice ->
            val action = choice.toItemAction(now, zone)!!
            assertTrue("$choice has an inverse", action.inverse() != null)
        }
    }

    @Test
    fun `inverse pairs are exact opposites`() {
        assertEquals(ItemAction.Reopen, ItemAction.Complete(force = true).inverse())
        assertEquals(ItemAction.Restore, ItemAction.Archive.inverse())
        assertEquals(ItemAction.Archive, ItemAction.Restore.inverse())
        assertEquals(ItemAction.Unpin, ItemAction.Pin.inverse())
        assertNull(ItemAction.Unsnooze.inverse())
        assertNull(ItemAction.AddTag("x").inverse())
    }
}
