package app.notesmcp.android.ui.feature.settings

import org.junit.Assert.assertEquals
import org.junit.Test

/** Ticking tabs quickly: each save carries every pick so far, and the server's answer shows once all are in. */
class TabPicksTest {
    private val server = listOf("today", "inbox")

    @Test
    fun `a second tick before the first is saved keeps the first`() {
        val picks = TabPicks()
        assertEquals(listOf("today", "inbox", "tasks"), picks.tap(server, "tasks"))
        assertEquals(listOf("today", "inbox", "tasks", "notes"), picks.tap(server, "notes"))
        assertEquals(listOf("today", "inbox", "tasks", "notes"), picks.shown(server))
    }

    @Test
    fun `the picks show until every save has answered, then the server's list does`() {
        val picks = TabPicks()
        picks.tap(server, "tasks")
        picks.tap(server, "notes")
        val confirmed = listOf("today", "inbox", "tasks")
        picks.answered()
        assertEquals(listOf("today", "inbox", "tasks", "notes"), picks.shown(confirmed))
        picks.answered()
        assertEquals(confirmed, picks.shown(confirmed))
    }

    @Test
    fun `clearing a tab takes it out`() {
        assertEquals(listOf("today"), TabPicks().tap(server, "inbox"))
    }
}
