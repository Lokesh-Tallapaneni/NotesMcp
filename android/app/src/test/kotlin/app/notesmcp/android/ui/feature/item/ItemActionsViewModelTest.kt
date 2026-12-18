package app.notesmcp.android.ui.feature.item

import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.ItemEditor
import app.notesmcp.android.domain.edit.ItemAction
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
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
class ItemActionsViewModelTest {
    private class FakeEditor(var result: AppResult<Unit> = AppResult.Success(Unit)) : ItemEditor {
        override fun canSendNow(): Boolean = true

        val performed = mutableListOf<ItemAction>()

        override suspend fun perform(itemId: String, action: ItemAction, refreshAfter: Boolean): AppResult<Unit> {
            performed += action
            return result
        }
    }

    private val editor = FakeEditor()
    private val canWrite = MutableStateFlow(true)
    private val online = MutableStateFlow(true)
    private val pinned = MutableStateFlow(false)
    private val source = MutableStateFlow<String?>("local")

    @Before
    fun setUp() = Dispatchers.setMain(UnconfinedTestDispatcher())

    @After
    fun tearDown() = Dispatchers.resetMain()

    private fun model() = ItemActionsViewModel("item1", editor, canWrite, online, pinned, source)

    private suspend fun kotlinx.coroutines.test.TestScope.watch(model: ItemActionsViewModel) {
        backgroundScope.launch { model.state.collect { } }
        runCurrent()
    }

    @Test
    fun `an action runs once online with a write key and reports done`() = runTest {
        val model = model().also { watch(it) }
        model.onEvent(ItemActionsEvent.Run(ItemAction.Archive))
        assertEquals(listOf<ItemAction>(ItemAction.Archive), editor.performed)
        val notice = model.state.value.notice
        assertTrue(notice is ActionNotice.Done && notice.action == ItemAction.Archive)
        assertFalse(model.state.value.busy)
    }

    @Test
    fun `a provider's item is not archived and the notice names its source`() = runTest {
        source.value = "github"
        val model = model().also { watch(it) }
        model.onEvent(ItemActionsEvent.Run(ItemAction.Archive))
        assertTrue(editor.performed.isEmpty())
        assertEquals(ActionNotice.ReadOnly(0, "github"), model.state.value.notice)
        assertTrue(model.state.value.providerItem)
    }

    @Test
    fun `a provider's item can still be completed`() = runTest {
        source.value = "todoist"
        val model = model().also { watch(it) }
        model.onEvent(ItemActionsEvent.Run(ItemAction.Complete()))
        assertEquals(listOf<ItemAction>(ItemAction.Complete()), editor.performed)
    }

    @Test
    fun `a read only refusal from the server names the item's source`() = runTest {
        source.value = "notion"
        editor.result = AppResult.Failure(AppError.ReadOnlyItem)
        val model = model().also { watch(it) }
        model.onEvent(ItemActionsEvent.Run(ItemAction.SetDue("2026-11-30T17:00:00+00:00")))
        assertEquals(ActionNotice.ReadOnly(0, "notion"), model.state.value.notice)
    }

    @Test
    fun `a local item is not treated as read only`() = runTest {
        val model = model().also { watch(it) }
        assertFalse(model.state.value.providerItem)
        model.onEvent(ItemActionsEvent.Run(ItemAction.Snooze("2026-11-30T09:00:00+00:00")))
        assertEquals(1, editor.performed.size)
    }

    @Test
    fun `offline the action is not attempted and the notice says why`() = runTest {
        val model = model().also { watch(it) }
        online.value = false
        runCurrent()
        model.onEvent(ItemActionsEvent.Run(ItemAction.Archive))
        assertTrue(editor.performed.isEmpty())
        assertEquals(true, (model.state.value.notice as ActionNotice.Unavailable).offline)
    }

    @Test
    fun `a view only key gets the view only notice`() = runTest {
        val model = model().also { watch(it) }
        canWrite.value = false
        runCurrent()
        model.onEvent(ItemActionsEvent.TappedUnavailable)
        assertEquals(false, (model.state.value.notice as ActionNotice.Unavailable).offline)
    }

    @Test
    fun `completing a blocked item offers to force it and forcing sends force`() = runTest {
        editor.result = AppResult.Failure(AppError.Blocked(2))
        val model = model().also { watch(it) }
        model.onEvent(ItemActionsEvent.Run(ItemAction.Complete()))
        assertTrue(model.state.value.forceCompleteOffered)
        editor.result = AppResult.Success(Unit)
        model.onEvent(ItemActionsEvent.ForceComplete)
        assertFalse(model.state.value.forceCompleteOffered)
        assertEquals(ItemAction.Complete(force = true), editor.performed.last())
    }

    @Test
    fun `a failed edit shows the error and is not offered a force`() = runTest {
        editor.result = AppResult.Failure(AppError.Conflict("changed"))
        val model = model().also { watch(it) }
        model.onEvent(ItemActionsEvent.Run(ItemAction.Rename("x", null)))
        assertTrue((model.state.value.notice as ActionNotice.Failed).error is AppError.Conflict)
        assertFalse(model.state.value.forceCompleteOffered)
    }

    @Test
    fun `a tick on a note changed elsewhere says nothing was ticked`() = runTest {
        editor.result = AppResult.Failure(AppError.Conflict("changed"))
        val model = model().also { watch(it) }
        model.onEvent(ItemActionsEvent.Run(ItemAction.TickBodyTask(2, true, "2026-12-18T09:00:00+00:00")))
        assertEquals(R.string.notice_stale_tick, (model.state.value.notice as ActionNotice.Message).messageRes)
    }

    @Test
    fun `a request that could not reach the server says it needs a connection`() = runTest {
        editor.result = AppResult.Failure(AppError.Offline)
        val model = model().also { watch(it) }
        model.onEvent(ItemActionsEvent.Run(ItemAction.Archive))
        assertEquals(true, (model.state.value.notice as ActionNotice.Unavailable).offline)
        assertFalse(model.state.value.busy)
    }

    @Test
    fun `dismissing only clears the notice it was for`() = runTest {
        val model = model().also { watch(it) }
        model.onEvent(ItemActionsEvent.Run(ItemAction.Pin))
        val first = model.state.value.notice!!.id
        model.onEvent(ItemActionsEvent.DismissNotice(first + 100))
        assertEquals(first, model.state.value.notice?.id)
        model.onEvent(ItemActionsEvent.DismissNotice(first))
        assertEquals(null, model.state.value.notice)
    }

    @Test
    fun `pin state comes from the item`() = runTest {
        val model = model().also { watch(it) }
        assertFalse(model.state.value.pinned)
        pinned.value = true
        runCurrent()
        assertTrue(model.state.value.pinned)
    }
}
