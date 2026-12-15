package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.Fixtures
import app.notesmcp.android.data.remote.dto.NavCountsDto
import app.notesmcp.android.domain.model.NavProject
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class NavCountsMapperTest {
    private val json = Json { ignoreUnknownKeys = true }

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

    @Test
    fun `the pages in use survive the trip through the local database`() {
        val dto = json.decodeFromString(NavCountsDto.serializer(), Fixtures.load("nav_counts"))
        assertEquals(setOf("agents", "review"), dto.toEntity().toDomain().pagesInUse)
    }

    @Test
    fun `the sidebar projects survive the trip through the local database in their order`() {
        val dto = json.decodeFromString(NavCountsDto.serializer(), Fixtures.load("nav_counts"))
        assertEquals(
            listOf(NavProject("p2", "Work", starred = true), NavProject("p3", "Data \u203a API", starred = true)),
            dto.toEntity().toDomain().projects
        )
    }

    @Test
    fun `counts with no projects list none`() {
        assertEquals(emptyList<NavProject>(), NavCountsDto(unsorted = 1).toEntity().toDomain().projects)
    }

    @Test
    fun `a server that does not say leaves every page shown`() {
        assertNull(NavCountsDto(unsorted = 1).toEntity().toDomain().pagesInUse)
    }
}
