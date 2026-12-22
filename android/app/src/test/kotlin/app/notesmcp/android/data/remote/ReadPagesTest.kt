package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Test

class ReadPagesTest {
    private data class Page(val rows: List<Int>, val next: String?)

    private val pages = mapOf<String?, Page>(
        null to Page(listOf(1), "b"),
        "b" to Page(listOf(2), "c"),
        "c" to Page(listOf(3), null)
    )

    private fun join(all: Page, page: Page) = Page(all.rows + page.rows, page.next)

    @Test
    fun `reads every page while there is a next cursor`() = runTest {
        val read = readPages(10, { AppResult.Success(pages.getValue(it)) }, Page::next, ::join)
        assertEquals(AppResult.Success(Page(listOf(1, 2, 3), null)), read)
    }

    @Test
    fun `a read stopped by the page cap keeps the cursor, so the answer still says there is more`() = runTest {
        val read = readPages(2, { AppResult.Success(pages.getValue(it)) }, Page::next, ::join)
        assertEquals(AppResult.Success(Page(listOf(1, 2), "c")), read)
    }

    @Test
    fun `a page that fails fails the read`() = runTest {
        val read = readPages(10, {
            if (it ==
                "c"
            ) {
                AppResult.Failure(AppError.Offline)
            } else {
                AppResult.Success(pages.getValue(it))
            }
        }, Page::next, ::join)
        assertEquals(AppResult.Failure(AppError.Offline), read)
    }

    @Test
    fun `reading everything stops at the list cap with the cursor kept`() = runTest {
        var asked = 0
        val read = readAllPages({ AppResult.Success(Page(listOf(++asked), "more")) }, Page::next, ::join)
        assertEquals(MAX_LIST_PAGES, asked)
        assertEquals("more", (read as AppResult.Success).value.next)
    }
}
