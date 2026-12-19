package app.notesmcp.android.data.outbox

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.ItemEditor
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.outbox.CheckOutcome
import app.notesmcp.android.domain.outbox.NewItem
import app.notesmcp.android.domain.outbox.OutboxAction
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class CaptureUndoTest {
    /** Answers withdrawCreate from a script, one answer per call, the last one repeating. */
    private class ScriptedOutbox(private val answers: List<AppResult<Withdrawal>>) : OutboxRepository {
        var asked = 0
        override val actions: Flow<List<OutboxAction>> = flowOf(emptyList())
        override val openCount: Flow<Int> = flowOf(0)

        override suspend fun withdrawCreate(localRef: String): AppResult<Withdrawal> =
            answers[minOf(asked++, answers.lastIndex)]

        override suspend fun createItem(item: NewItem): AppResult<String> = error("not used")

        override suspend fun createProject(name: String): AppResult<String> = error("not used")

        override suspend fun createTag(name: String): AppResult<Unit> = error("not used")

        override suspend fun queueChange(itemId: String, action: ItemAction): AppResult<Unit> = error("not used")

        override suspend fun renamePending(localRef: String, title: String): AppResult<Unit> = error("not used")

        override suspend fun discard(id: Long) = Unit

        override suspend fun retry(id: Long) = Unit

        override suspend fun sendAnyway(id: Long) = Unit

        override suspend fun completeAnyway(id: Long) = Unit
        override suspend fun applyAnyway(id: Long) = Unit

        override suspend fun createWithoutProject(id: Long) = Unit

        override suspend fun check(id: Long): AppResult<CheckOutcome> = error("not used")
    }

    private class RecordingEditor(private val result: AppResult<Unit> = AppResult.Success(Unit)) : ItemEditor {
        override fun canSendNow(): Boolean = true

        val performed = mutableListOf<Pair<String, ItemAction>>()

        override suspend fun perform(itemId: String, action: ItemAction, refreshAfter: Boolean): AppResult<Unit> {
            performed += itemId to action
            return result
        }
    }

    private fun sent(id: String) = AppResult.Success(Withdrawal.Sent(id))

    private val inFlight = AppResult.Success(Withdrawal.InFlight)

    @Test
    fun `an unsent create is dropped and nothing is archived`() = runTest {
        val editor = RecordingEditor()
        val outbox = ScriptedOutbox(listOf(AppResult.Success(Withdrawal.Dropped)))
        assertEquals(AppResult.Success(Unit), CaptureUndo(outbox, editor).undo("local:1"))
        assertTrue(editor.performed.isEmpty())
    }

    @Test
    fun `a create the server already has is archived`() = runTest {
        val editor = RecordingEditor()
        CaptureUndo(ScriptedOutbox(listOf(sent("srv1"))), editor).undo("local:1")
        assertEquals(listOf("srv1" to ItemAction.Archive), editor.performed)
    }

    @Test
    fun `a create being sent is waited for and then archived, not dropped`() = runTest {
        val outbox = ScriptedOutbox(listOf(inFlight, inFlight, sent("srv1")))
        val editor = RecordingEditor()
        val waits = mutableListOf<Long>()
        val result = CaptureUndo(outbox, editor) { waits += it }.undo("local:1")
        assertEquals(AppResult.Success(Unit), result)
        assertEquals(listOf("srv1" to ItemAction.Archive), editor.performed)
        assertEquals(2, waits.size)
        assertEquals(3, outbox.asked)
    }

    @Test
    fun `a send that never answers says so and archives nothing`() = runTest {
        val editor = RecordingEditor()
        val result = CaptureUndo(ScriptedOutbox(listOf(inFlight)), editor) { }.undo("local:1")
        assertTrue(result is AppResult.Failure)
        assertTrue(editor.performed.isEmpty())
    }

    @Test
    fun `a capture that is no longer queued says so`() = runTest {
        val outbox = ScriptedOutbox(listOf(AppResult.Failure(AppError.NotFound)))
        assertEquals(AppResult.Failure(AppError.NotFound), CaptureUndo(outbox, RecordingEditor()).undo("x"))
    }

    @Test
    fun `a failed archive is reported, not swallowed`() = runTest {
        val editor = RecordingEditor(AppResult.Failure(AppError.NotFound))
        val result = CaptureUndo(ScriptedOutbox(listOf(sent("srv1"))), editor).undo("local:1")
        assertEquals(AppResult.Failure(AppError.NotFound), result)
    }

    @Test
    fun `how far a create got decides what taking it back means`() {
        assertEquals(Withdrawal.Dropped, withdrawalFor("PENDING", null, null))
        assertEquals(Withdrawal.InFlight, withdrawalFor("SENDING", 5L, null))
        assertEquals(Withdrawal.InFlight, withdrawalFor("PENDING", 5L, null))
        assertEquals(Withdrawal.InFlight, withdrawalFor("NEEDS_ATTENTION", 5L, null))
        assertEquals(Withdrawal.Sent("srv1"), withdrawalFor("SENDING", 5L, "srv1"))
        assertEquals(Withdrawal.Sent("srv1"), withdrawalFor("DONE", 5L, "srv1"))
    }
}
