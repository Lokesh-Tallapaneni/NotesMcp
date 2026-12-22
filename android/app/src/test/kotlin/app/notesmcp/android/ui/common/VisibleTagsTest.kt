package app.notesmcp.android.ui.common

import org.junit.Assert.assertEquals
import org.junit.Test

class VisibleTagsTest {
    @Test
    fun `a row lists at most two tags`() {
        assertEquals(listOf("a", "b"), visibleTags(listOf("a", "b", "c", "d"), ROW_MAX_TAGS))
    }

    @Test
    fun `fewer tags than the cap are all listed`() {
        assertEquals(listOf("a"), visibleTags(listOf("a"), ROW_MAX_TAGS))
    }

    @Test
    fun `a cap of zero or less lists none`() {
        assertEquals(emptyList<String>(), visibleTags(listOf("a"), 0))
        assertEquals(emptyList<String>(), visibleTags(listOf("a"), -1))
    }

    @Test
    fun `a note row lists two tags then the rest as a count`() {
        assertEquals("#a · #b · +2", noteTagLine(listOf("a", "b", "c", "d"), "+2"))
        assertEquals("#a · #b", noteTagLine(listOf("a", "b"), null))
        assertEquals("", noteTagLine(emptyList(), null))
    }
}
