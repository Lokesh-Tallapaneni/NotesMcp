package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.dto.NavCountsDto
import org.junit.Assert.assertEquals
import org.junit.Test

class NavCountsMapperTest {
    @Test
    fun `the review count reaches the screen`() {
        val counts = NavCountsDto(unsorted = 2, review = 5).toEntity().toDomain()
        assertEquals(5, counts.review)
        assertEquals(2, counts.inbox)
    }

    @Test
    fun `an older server that sends no review count shows none`() {
        assertEquals(0, NavCountsDto(unsorted = 2).toEntity().toDomain().review)
    }
}
