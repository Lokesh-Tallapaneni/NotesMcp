package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.remote.dto.ItemDto
import app.notesmcp.android.data.remote.dto.ItemPageDto
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.NotesPage
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CollectPagesTest {
    private fun item(id: String, archived: Boolean = false) = ItemDto(
        id = id,
        title = id,
        source = "local",
        createdAt = "2026-11-26T00:00:00Z",
        updatedAt = "2026-11-26T00:00:00Z",
        archived = archived
    )

    private fun page(items: List<ItemDto>, next: String?) =
        AppResult.Success(ItemPageDto(items, nextCursor = next))

    private val active = List(150) { item("a$it") }

    private val pages = mapOf(
        null to ItemPageDto(listOf(item("a"), item("b")), total = 5, nextCursor = "c1"),
        "c1" to ItemPageDto(listOf(item("c"), item("d")), nextCursor = "c2"),
        "c2" to ItemPageDto(listOf(item("e")))
    )

    @Test
    fun `the budget of pages is read and the first page's total is kept`() = runTest {
        val two = collectPages(2, { AppResult.Success(pages.getValue(it)) }) as AppResult.Success
        assertEquals(listOf("a", "b", "c", "d"), two.value.items.map { it.id })
        assertEquals("c2", two.value.nextCursor)
        assertEquals(5, two.value.total)
        val all = collectPages(3, { AppResult.Success(pages.getValue(it)) }) as AppResult.Success
        assertEquals(5, all.value.items.size)
        assertEquals(null, all.value.nextCursor)
    }

    @Test
    fun `notes left counts only what the server says remains`() {
        val four =
            List(4) { NoteSummary("$it", "$it", "", "", "local", isTask = false, done = false, archived = false) }
        assertEquals(6, NotesPage(four, total = 10, more = true).left)
        assertEquals(0, NotesPage(four, total = null, more = true).left)
        assertEquals(0, NotesPage(four, total = 10, more = false).left)
    }

    @Test
    fun `emptying a partly read archive names every archived item, not the loaded ones`() {
        val four =
            List(4) { NoteSummary("$it", "$it", "", "", "local", isTask = false, done = false, archived = true) }
        assertEquals(12_000, NotesPage(four, total = 12_000, more = true).count)
        // A server that gives no total: the rows shown are the best count there is.
        assertEquals(4, NotesPage(four, total = null, more = true).count)
        // A total older than a row added since never names fewer than are listed.
        assertEquals(4, NotesPage(four, total = 3, more = false).count)
    }

    @Test
    fun `archived items behind 150 recent active ones are still found`() = runTest {
        val cursors = mutableListOf<String?>()
        val behind = mapOf<String?, AppResult<ItemPageDto>>(
            null to page(active.take(100), "c1"),
            "c1" to page(active.drop(100) + item("old", archived = true), "c2"),
            "c2" to page(listOf(item("older", archived = true)), null)
        )
        val result = collectPages(20, { cursor ->
            cursors += cursor
            behind.getValue(cursor)
        }) { it.archived }
        val found = (result as AppResult.Success).value
        assertEquals(listOf("old", "older"), found.items.map { it.id })
        assertNull(found.nextCursor)
        assertEquals(listOf(null, "c1", "c2"), cursors)
    }

    @Test
    fun `nothing archived anywhere is an empty archive, not a cut one`() = runTest {
        val result = collectPages(20, { page(active, null) }) { it.archived }
        assertTrue((result as AppResult.Success).value.items.isEmpty())
        assertNull(result.value.nextCursor)
    }

    @Test
    fun `reaching the page limit with more to read marks the result cut`() = runTest {
        var calls = 0
        val result = collectPages(3, {
            calls++
            page(listOf(item("x$calls", archived = true)), "next")
        }) { it.archived }
        assertEquals(3, calls)
        assertNotNull((result as AppResult.Success).value.nextCursor)
        assertEquals(3, result.value.items.size)
    }

    @Test
    fun `a failed page fails the whole read so the saved archive stays`() = runTest {
        val result = collectPages(20, { if (it == null) page(active, "c1") else AppResult.Failure(AppError.Offline) })
        assertEquals(AppError.Offline, (result as AppResult.Failure).error)
    }

    @Test
    fun `an item repeated across pages is kept once`() = runTest {
        val repeated = mapOf<String?, AppResult<ItemPageDto>>(
            null to page(listOf(item("n1"), item("n2")), "c1"),
            "c1" to page(listOf(item("n2"), item("n3")), null)
        )
        val result = collectPages(20, { repeated.getValue(it) })
        assertEquals(listOf("n1", "n2", "n3"), (result as AppResult.Success).value.items.map { it.id })
    }
}
