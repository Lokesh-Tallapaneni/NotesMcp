package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.edit.ItemAction
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.delay
import kotlinx.coroutines.test.currentTime
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class BatchEditorTest {
    private class FakeEditor(private val failing: Map<String, AppError> = emptyMap()) : ItemEditor {
        val seen = mutableListOf<String>()
        val refreshFlags = mutableListOf<Boolean>()
        var inFlight = 0
        var peak = 0

        override suspend fun perform(itemId: String, action: ItemAction, refreshAfter: Boolean): AppResult<Unit> {
            seen += itemId
            refreshFlags += refreshAfter
            inFlight++
            peak = maxOf(peak, inFlight)
            delay(10)
            inFlight--
            return failing[itemId]?.let { AppResult.Failure(it) } ?: AppResult.Success(Unit)
        }
    }

    private var refreshes = 0

    private fun batch(editor: ItemEditor) = DefaultBatchEditor(editor) { refreshes++ }

    @Test
    fun `every item gets its own call and the lists are re-read once`() = runTest {
        val editor = FakeEditor()
        val result = batch(editor).perform(listOf("a", "b", "c"), ItemAction.Archive)
        assertEquals(3, result.succeeded)
        assertTrue(result.failures.isEmpty())
        assertEquals(setOf("a", "b", "c"), editor.seen.toSet())
        assertEquals(listOf(false, false, false), editor.refreshFlags)
        assertEquals(1, refreshes)
    }

    @Test
    fun `no more than four calls are in flight at once`() = runTest {
        val editor = FakeEditor()
        batch(editor).perform((1..20).map { "item$it" }, ItemAction.Archive)
        assertEquals(4, editor.peak)
        assertTrue("20 calls of 10 ms in groups of 4 take 50 ms", currentTime >= 50)
    }

    @Test
    fun `failures are reported per item and the rest still go through`() = runTest {
        val editor = FakeEditor(mapOf("b" to AppError.Blocked(2), "d" to AppError.NotFound))
        val result = batch(editor).perform(listOf("a", "b", "c", "d"), ItemAction.Complete())
        assertEquals(2, result.succeeded)
        assertEquals(2, result.failed)
        assertEquals(AppError.Blocked(2), result.failures["b"])
        assertEquals(AppError.NotFound, result.failures["d"])
        assertEquals(1, refreshes)
    }

    @Test
    fun `when nothing changed nothing is re-read`() = runTest {
        val editor = FakeEditor(mapOf("a" to AppError.NotFound))
        batch(editor).perform(listOf("a"), ItemAction.Archive)
        assertEquals(0, refreshes)
    }

    @Test
    fun `a repeated id is sent once`() = runTest {
        val editor = FakeEditor()
        val result = batch(editor).perform(listOf("a", "a", "b"), ItemAction.Pin)
        assertEquals(2, result.succeeded)
        assertEquals(2, editor.seen.size)
    }
}
