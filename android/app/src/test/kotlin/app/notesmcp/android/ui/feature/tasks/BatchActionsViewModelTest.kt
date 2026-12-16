package app.notesmcp.android.ui.feature.tasks

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.data.repository.BatchEditor
import app.notesmcp.android.data.repository.BatchResult
import app.notesmcp.android.domain.edit.ItemAction
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class BatchActionsViewModelTest {
    private class FakeBatch(var failures: Map<String, AppError> = emptyMap()) : BatchEditor {
        val calls = mutableListOf<Pair<List<String>, ItemAction>>()

        override suspend fun perform(ids: List<String>, action: ItemAction): BatchResult {
            calls += ids to action
            return BatchResult(ids.size - ids.count { it in failures }, failures.filterKeys { it in ids })
        }
    }

    private val batch = FakeBatch()
    private val canWrite = MutableStateFlow(true)
    private val online = MutableStateFlow(true)

    @Before
    fun setUp() = Dispatchers.setMain(UnconfinedTestDispatcher())

    @After
    fun tearDown() = Dispatchers.resetMain()

    private fun TestScope.model(): BatchActionsViewModel {
        val model = BatchActionsViewModel(batch, canWrite, online)
        backgroundScope.launch { model.state.collect { } }
        runCurrent()
        return model
    }

    @Test
    fun `tapping toggles an item in and out of the selection`() = runTest {
        val model = model()
        model.onEvent(BatchEvent.Toggle("a"))
        model.onEvent(BatchEvent.Toggle("b"))
        assertEquals(setOf("a", "b"), model.state.value.selected)
        assertTrue(model.state.value.selecting)
        model.onEvent(BatchEvent.Toggle("a"))
        assertEquals(setOf("b"), model.state.value.selected)
        model.onEvent(BatchEvent.ClearSelection)
        assertFalse(model.state.value.selecting)
    }

    @Test
    fun `an action on the selection runs once for those items and clears it`() = runTest {
        val model = model()
        model.onEvent(BatchEvent.Toggle("a"))
        model.onEvent(BatchEvent.Toggle("b"))
        model.onEvent(BatchEvent.RunOnSelection(ItemAction.Archive))
        assertEquals(listOf(listOf("a", "b") to ItemAction.Archive), batch.calls)
        val notice = model.state.value.notice
        assertTrue(notice is BatchNotice.Done && notice.count == 2)
        assertTrue(model.state.value.selected.isEmpty())
    }

    @Test
    fun `a swipe on one item names it in the notice`() = runTest {
        val model = model()
        model.onEvent(BatchEvent.RunOn("a", ItemAction.Complete(), title = "Call Sam"))
        val notice = model.state.value.notice as BatchNotice.Done
        assertEquals("Call Sam", notice.title)
        assertEquals(1, notice.count)
    }

    @Test
    fun `a selection is counted and not named`() = runTest {
        val model = model()
        model.onEvent(BatchEvent.Toggle("a"))
        model.onEvent(BatchEvent.RunOnSelection(ItemAction.Complete()))
        assertEquals(null, (model.state.value.notice as BatchNotice.Done).title)
    }

    @Test
    fun `items that failed stay selected so they can be retried`() = runTest {
        batch.failures = mapOf("b" to AppError.Blocked(1))
        val model = model()
        model.onEvent(BatchEvent.Toggle("a"))
        model.onEvent(BatchEvent.Toggle("b"))
        model.onEvent(BatchEvent.RunOnSelection(ItemAction.Complete()))
        val notice = model.state.value.notice as BatchNotice.Partial
        assertEquals(1, notice.done)
        assertEquals(1, notice.failed)
        assertEquals(setOf("b"), model.state.value.selected)
    }

    @Test
    fun `when everything failed the notice is the error`() = runTest {
        batch.failures = mapOf("a" to AppError.NotFound)
        val model = model()
        model.onEvent(BatchEvent.RunOn("a", ItemAction.Pin))
        assertEquals(AppError.NotFound, (model.state.value.notice as BatchNotice.Failed).error)
    }

    @Test
    fun `offline or view only nothing is sent`() = runTest {
        val model = model()
        online.value = false
        runCurrent()
        model.onEvent(BatchEvent.RunOn("a", ItemAction.Archive))
        assertEquals(true, (model.state.value.notice as BatchNotice.Unavailable).offline)
        online.value = true
        canWrite.value = false
        runCurrent()
        model.onEvent(BatchEvent.RunOn("a", ItemAction.Archive))
        assertEquals(false, (model.state.value.notice as BatchNotice.Unavailable).offline)
        assertTrue(batch.calls.isEmpty())
    }

    @Test
    fun `running on nothing does nothing`() = runTest {
        val model = model()
        model.onEvent(BatchEvent.RunOnSelection(ItemAction.Archive))
        assertTrue(batch.calls.isEmpty())
        assertEquals(null, model.state.value.notice)
    }

    @Test
    fun `undo reverses exactly the items that changed`() = runTest {
        batch.failures = mapOf("b" to AppError.Blocked(1))
        val model = model()
        model.onEvent(BatchEvent.Toggle("a"))
        model.onEvent(BatchEvent.Toggle("b"))
        model.onEvent(BatchEvent.RunOnSelection(ItemAction.Complete()))
        val notice = model.state.value.notice as BatchNotice.Partial
        assertEquals(1, notice.done)
        batch.failures = emptyMap()
        model.onEvent(BatchEvent.RunOn("c", ItemAction.Archive))
        val done = model.state.value.notice as BatchNotice.Done
        assertEquals(listOf("c"), done.changed)
        model.onEvent(BatchEvent.Undo(done.id))
        assertEquals(listOf("c") to ItemAction.Restore, batch.calls.last())
        val after = model.state.value.notice as BatchNotice.Done
        assertTrue("an undo cannot itself be undone", after.changed.isEmpty())
    }

    @Test
    fun `undo of a named swipe still names the item`() = runTest {
        val model = model()
        model.onEvent(BatchEvent.RunOn("a", ItemAction.Complete(), title = "Call Sam"))
        val done = model.state.value.notice as BatchNotice.Done
        model.onEvent(BatchEvent.Undo(done.id))
        val after = model.state.value.notice as BatchNotice.Done
        assertEquals(ItemAction.Reopen, after.action)
        assertEquals("Call Sam", after.title)
    }

    @Test
    fun `undo of an older notice does nothing`() = runTest {
        val model = model()
        model.onEvent(BatchEvent.RunOn("a", ItemAction.Complete()))
        val first = (model.state.value.notice as BatchNotice.Done).id
        model.onEvent(BatchEvent.RunOn("b", ItemAction.Complete()))
        val calls = batch.calls.size
        model.onEvent(BatchEvent.Undo(first))
        assertEquals(calls, batch.calls.size)
    }

    @Test
    fun `actions with no exact opposite offer no undo`() = runTest {
        val model = model()
        model.onEvent(BatchEvent.RunOn("a", ItemAction.AddTag("x")))
        val notice = model.state.value.notice as BatchNotice.Done
        model.onEvent(BatchEvent.Undo(notice.id))
        assertEquals(1, batch.calls.size)
    }

    @Test
    fun `select all puts every row shown into the selection`() = runTest {
        val model = model()
        model.onEvent(BatchEvent.Toggle("a"))
        model.onEvent(BatchEvent.SelectAll(listOf("a", "b", "c")))
        assertEquals(setOf("a", "b", "c"), model.state.value.selected)
    }

    @Test
    fun `a move names where the items went`() = runTest {
        val model = model()
        model.onEvent(BatchEvent.SelectAll(listOf("a", "b")))
        model.onEvent(BatchEvent.RunOnSelection(ItemAction.MoveToProject("p1"), target = "Data › API"))
        val notice = model.state.value.notice as BatchNotice.Done
        assertEquals("Data › API", notice.target)
        assertEquals(listOf(listOf("a", "b") to ItemAction.MoveToProject("p1")), batch.calls)
    }

    @Test
    fun `the list is read again after any batch that changed something, even a partial one`() {
        assertTrue(BatchNotice.Done(1, 2, ItemAction.Complete()).changedTheList())
        assertTrue(BatchNotice.Partial(2, done = 1, failed = 1, firstError = AppError.Offline).changedTheList())
        assertFalse(BatchNotice.Failed(3, AppError.Offline).changedTheList())
        assertFalse(BatchNotice.Unavailable(4, offline = true).changedTheList())
    }
}
