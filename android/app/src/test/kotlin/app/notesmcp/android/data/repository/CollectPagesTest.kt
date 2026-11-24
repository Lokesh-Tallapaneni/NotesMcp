package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.remote.dto.ItemDto
import app.notesmcp.android.data.remote.dto.ItemPageDto
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CollectPagesTest {
    private fun item(id: String, archived: Boolean = false) =
        ItemDto(id = id, title = id, createdAt = "x", updatedAt = "x", archived = archived)

    private fun page(items: List<ItemDto>, next: String?) =
        AppResult.Success(ItemPageDto(items, nextCursor = next, hasMore = next != null))

    private val active = List(150) { item("a$it") }

    @Test
    fun `archived items behind 150 recent active ones are still found`() = runTest {
        val cursors = mutableListOf<String?>()
        val pages = mapOf<String?, AppResult<ItemPageDto>>(
            null to page(active.take(100), "c1"),
            "c1" to page(active.drop(100) + item("old", archived = true), "c2"),
            "c2" to page(listOf(item("older", archived = true)), null)
        )
        val result = collectPages(20, { cursor ->
            cursors += cursor
            pages.getValue(cursor)
        }) { it.archived }
        val found = (result as AppResult.Success).value
        assertEquals(listOf("old", "older"), found.items.map { it.id })
        assertFalse(found.truncated)
        assertEquals(listOf(null, "c1", "c2"), cursors)
    }

    @Test
    fun `nothing archived anywhere is an empty archive, not a cut one`() = runTest {
        val result = collectPages(20, { page(active, null) }) { it.archived }
        assertTrue((result as AppResult.Success).value.items.isEmpty())
        assertFalse(result.value.truncated)
    }

    @Test
    fun `reaching the page limit with more to read marks the result cut`() = runTest {
        var calls = 0
        val result = collectPages(3, {
            calls++
            page(listOf(item("x$calls", archived = true)), "next")
        }) { it.archived }
        assertEquals(3, calls)
        assertTrue((result as AppResult.Success).value.truncated)
        assertEquals(3, result.value.items.size)
    }

    @Test
    fun `a failed page fails the whole read so the saved archive stays`() = runTest {
        val result = collectPages(20, { if (it == null) page(active, "c1") else AppResult.Failure(AppError.Offline) })
        assertEquals(AppError.Offline, (result as AppResult.Failure).error)
    }

    @Test
    fun `an item repeated across pages is kept once`() = runTest {
        val pages = mapOf<String?, AppResult<ItemPageDto>>(
            null to page(listOf(item("n1"), item("n2")), "c1"),
            "c1" to page(listOf(item("n2"), item("n3")), null)
        )
        val result = collectPages(20, { pages.getValue(it) })
        assertEquals(listOf("n1", "n2", "n3"), (result as AppResult.Success).value.items.map { it.id })
    }
}
