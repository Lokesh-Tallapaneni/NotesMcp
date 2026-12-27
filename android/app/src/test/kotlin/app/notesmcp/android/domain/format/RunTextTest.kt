package app.notesmcp.android.domain.format

import org.junit.Assert.assertEquals
import org.junit.Test

class RunTextTest {
    @Test
    fun `a time taken reads as on the web`() {
        val said = listOf(0L, 41L, 120L, 125L, 3_780L).map(::tookText)
        assertEquals(listOf("0 s", "41 s", "2 min", "2 min 5 s", "1 h 3 min"), said)
    }
}
