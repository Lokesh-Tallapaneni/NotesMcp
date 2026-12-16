package app.notesmcp.android.domain.format

import org.junit.Assert.assertEquals
import org.junit.Test

class SearchMatchesTest {
    @Test
    fun `every match is found whatever its case`() {
        assertEquals(listOf(4..10, 19..25), matchRanges("The Release is on, release", "release"))
    }

    @Test
    fun `matches do not overlap`() {
        assertEquals(listOf(0..1, 2..3), matchRanges("aaaa", "aa"))
    }

    @Test
    fun `a blank query or no match marks nothing`() {
        assertEquals(emptyList<IntRange>(), matchRanges("text", " "))
        assertEquals(emptyList<IntRange>(), matchRanges("text", "zz"))
    }
}
