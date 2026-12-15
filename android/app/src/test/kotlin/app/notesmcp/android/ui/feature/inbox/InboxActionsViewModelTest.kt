package app.notesmcp.android.ui.feature.inbox

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.ChangeReviewer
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
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class InboxActionsViewModelTest {
    private class FakeReviewer(var result: AppResult<Unit> = AppResult.Success(Unit)) : ChangeReviewer {
        val calls = mutableListOf<String>()

        override suspend fun accept(changeId: Long): AppResult<Unit> = result.also { calls += "accept $changeId" }

        override suspend fun revert(changeId: Long): AppResult<Unit> = result.also { calls += "revert $changeId" }

        override suspend fun restore(changeId: Long): AppResult<Unit> = result.also { calls += "restore $changeId" }

        override suspend fun acceptAll(): AppResult<Unit> = result.also { calls += "all" }
    }

    private val reviewer = FakeReviewer()
    private val canWrite = MutableStateFlow(true)
    private val online = MutableStateFlow(true)
    private val label = MutableStateFlow<String?>("Android app")

    @Before
    fun setUp() = Dispatchers.setMain(UnconfinedTestDispatcher())

    @After
    fun tearDown() = Dispatchers.resetMain()

    private fun TestScope.model(): InboxActionsViewModel {
        val model = InboxActionsViewModel(reviewer, canWrite, online, label)
        backgroundScope.launch { model.state.collect { } }
        runCurrent()
        return model
    }

    @Test
    fun `keep and undo carry the item's title to the toast`() = runTest {
        val model = model()
        model.onEvent(InboxActionsEvent.Accept(1, "Pay rent"))
        assertEquals("Pay rent", (model.state.value.notice as ReviewNotice.Accepted).title)
        model.onEvent(InboxActionsEvent.Revert(2, "Buy milk"))
        assertEquals("Buy milk", (model.state.value.notice as ReviewNotice.Reverted).title)
    }

    @Test
    fun `an undo can be undone by putting the change back`() = runTest {
        val model = model()
        model.onEvent(InboxActionsEvent.Revert(2, "Buy milk"))
        assertEquals(listOf(2L), (model.state.value.notice as ReviewNotice.Reverted).changeIds)
        model.onEvent(InboxActionsEvent.Restore(listOf(2)))
        assertEquals(listOf("revert 2", "restore 2"), reviewer.calls)
        assertEquals(null, model.state.value.notice)
    }

    @Test
    fun `an undone run is put back oldest first and a refusal is shown`() = runTest {
        val model = model()
        model.onEvent(InboxActionsEvent.ReviewRun(listOf(4, 3), keep = false))
        assertEquals(listOf(4L, 3L), (model.state.value.notice as ReviewNotice.RunReviewed).undone)
        reviewer.result = AppResult.Failure(AppError.Conflict("title changed since this edit"))
        model.onEvent(InboxActionsEvent.Restore(listOf(4, 3)))
        assertEquals(listOf("revert 4", "revert 3", "restore 3", "restore 4"), reviewer.calls)
        assertTrue(model.state.value.notice is ReviewNotice.Failed)
    }

    @Test
    fun `a kept run has nothing to put back`() = runTest {
        val model = model()
        model.onEvent(InboxActionsEvent.ReviewRun(listOf(5), keep = true))
        assertEquals(emptyList<Long>(), (model.state.value.notice as ReviewNotice.RunReviewed).undone)
    }

    @Test
    fun `accept revert and accept all each reach the server once and report`() = runTest {
        val model = model()
        model.onEvent(InboxActionsEvent.Accept(1))
        assertTrue(model.state.value.notice is ReviewNotice.Accepted)
        model.onEvent(InboxActionsEvent.Revert(2))
        assertTrue(model.state.value.notice is ReviewNotice.Reverted)
        model.onEvent(InboxActionsEvent.AcceptAll)
        assertTrue(model.state.value.notice is ReviewNotice.AllAccepted)
        assertEquals(listOf("accept 1", "revert 2", "all"), reviewer.calls)
    }

    @Test
    fun `a run is kept or undone change by change and the toast counts them`() = runTest {
        val model = model()
        model.onEvent(InboxActionsEvent.ReviewRun(listOf(3, 2, 1), keep = false))
        assertEquals(listOf("revert 3", "revert 2", "revert 1"), reviewer.calls)
        val undone = model.state.value.notice as ReviewNotice.RunReviewed
        assertEquals(listOf(false, 3, 0), listOf(undone.kept, undone.done, undone.failed))

        reviewer.result = AppResult.Failure(AppError.Conflict("changed since"))
        model.onEvent(InboxActionsEvent.ReviewRun(listOf(5, 4), keep = true))
        val refused = model.state.value.notice as ReviewNotice.RunReviewed
        assertEquals(listOf(true, 0, 2), listOf(refused.kept, refused.done, refused.failed))
        assertEquals(AppError.Conflict("changed since"), refused.firstError)
    }

    @Test
    fun `offline or view only nothing is sent and the notice says which`() = runTest {
        val model = model()
        online.value = false
        runCurrent()
        model.onEvent(InboxActionsEvent.Accept(1))
        assertEquals(true, (model.state.value.notice as ReviewNotice.Unavailable).offline)
        online.value = true
        canWrite.value = false
        runCurrent()
        model.onEvent(InboxActionsEvent.AcceptAll)
        assertEquals(false, (model.state.value.notice as ReviewNotice.Unavailable).offline)
        assertTrue(reviewer.calls.isEmpty())
    }

    @Test
    fun `already reviewed elsewhere reads as done not as an error`() = runTest {
        reviewer.result = AppResult.Failure(AppError.AlreadyReviewed)
        val model = model()
        model.onEvent(InboxActionsEvent.Accept(1))
        assertTrue(model.state.value.notice is ReviewNotice.Accepted)
    }

    @Test
    fun `a revert the server refuses because the item changed is shown as a failure not as reverted`() = runTest {
        val refused = AppError.Conflict("title changed since this edit; revert it by hand")
        reviewer.result = AppResult.Failure(refused)
        val model = model()
        model.onEvent(InboxActionsEvent.Revert(1))
        assertEquals(refused, (model.state.value.notice as ReviewNotice.Failed).error)
    }

    @Test
    fun `other failures are shown`() = runTest {
        reviewer.result = AppResult.Failure(AppError.NotFound)
        val model = model()
        model.onEvent(InboxActionsEvent.Revert(1))
        assertEquals(AppError.NotFound, (model.state.value.notice as ReviewNotice.Failed).error)
    }

    @Test
    fun `the own key label is exposed so its changes are not offered for review`() = runTest {
        assertEquals("Android app", model().state.value.ownLabel)
    }
}
