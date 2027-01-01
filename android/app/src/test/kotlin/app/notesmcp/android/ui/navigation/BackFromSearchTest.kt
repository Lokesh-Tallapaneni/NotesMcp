package app.notesmcp.android.ui.navigation

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** Back from a search that a [[Title]] link opened returns to the page with the link. */
class BackFromSearchTest {
    private val note = PageMove(listOf(DetailRoute.Item("hub")), Destination.NOTES, opened = "hub\nbeta")
    private val search = PageMove(emptyList(), Destination.SEARCH)

    @Test
    fun `a search opened by a link remembers the page it was on`() {
        assertEquals(note, search.copy(text = "Gamma later").backFromSearch(note, before = null))
    }

    @Test
    fun `a result opened beside the search keeps the way back`() {
        val result = PageMove(listOf(DetailRoute.Item("found")))
        assertEquals(note, result.backFromSearch(search, before = note))
    }

    @Test
    fun `going to another main screen or to Search itself forgets it`() {
        assertNull(PageMove(emptyList(), Destination.TASKS).backFromSearch(search, before = note))
        assertNull(search.backFromSearch(note, before = note))
    }

    @Test
    fun `going back forgets it, so the next Back leaves the note as usual`() {
        assertNull(note.backFromSearch(search, before = note))
    }

    @Test
    fun `the way back survives being saved`() {
        assertEquals(note, PageMove.restored(PageMove.saved(note)))
    }
}
