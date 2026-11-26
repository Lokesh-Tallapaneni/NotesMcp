package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.remote.dto.ItemDto
import app.notesmcp.android.data.remote.dto.ItemPageDto
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.NotesPage
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class CollectPagesTest {
    private fun item(
        id: String
    ) = ItemDto(id = id, title = id, createdAt = "2026-11-26T00:00:00Z", updatedAt = "2026-11-26T00:00:00Z")

    private val pages = mapOf(
        null to ItemPageDto(listOf(item("a"), item("b")), total = 5, nextCursor = "c1", hasMore = true),
        "c1" to ItemPageDto(listOf(item("c"), item("d")), nextCursor = "c2", hasMore = true),
        "c2" to ItemPageDto(listOf(item("e")))
    )

    @Test
    fun `the budget of pages is read and the first page's total is kept`() = runTest {
        val two = collectPages(2, { AppResult.Success(pages.getValue(it)) }) as AppResult.Success
        assertEquals(listOf("a", "b", "c", "d"), two.value.items.map { it.id })
        assertTrue(two.value.truncated)
        assertEquals(5, two.value.total)
        val all = collectPages(3, { AppResult.Success(pages.getValue(it)) }) as AppResult.Success
        assertEquals(5, all.value.items.size)
        assertEquals(false, all.value.truncated)
    }

    @Test
    fun `notes left counts only what the server says remains`() {
        val four =
            List(4) { NoteSummary("$it", "$it", "", "", "local", isTask = false, done = false, archived = false) }
        assertEquals(6, NotesPage(four, total = 10, more = true).left)
        assertEquals(0, NotesPage(four, total = null, more = true).left)
        assertEquals(0, NotesPage(four, total = 10, more = false).left)
    }
}
