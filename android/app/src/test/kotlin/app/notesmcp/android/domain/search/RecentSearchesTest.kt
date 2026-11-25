package app.notesmcp.android.domain.search

import org.junit.Assert.assertEquals
import org.junit.Test

class RecentSearchesTest {
    @Test
    fun `a new search goes first`() {
        assertEquals(listOf("pay", "rent"), RecentSearches.add(listOf("rent"), "pay"))
    }

    @Test
    fun `a repeat moves to the front instead of appearing twice`() {
        assertEquals(listOf("Rent", "pay"), RecentSearches.add(listOf("pay", "rent"), " Rent "))
    }

    @Test
    fun `only the newest five are kept`() {
        val five = listOf("a", "b", "c", "d", "e")
        assertEquals(listOf("f", "a", "b", "c", "d"), RecentSearches.add(five, "f"))
    }

    @Test
    fun `a blank search is not kept`() {
        assertEquals(listOf("a"), RecentSearches.add(listOf("a"), "   "))
    }
}
