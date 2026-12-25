package app.notesmcp.android.ui.feature.review

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.ChangeReviewer
import kotlinx.coroutines.CompletableDeferred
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
class ReviewActionsViewModelTest {
    private class FakeReviewer(var result: AppResult<Unit> = AppResult.Success(Unit)) : ChangeReviewer {
        val calls = mutableListOf<String>()

        /** Set to hold a revert until it completes, as a slow server does. */
        var gate: CompletableDeferred<Unit>? = null

        override suspend fun accept(changeId: Long): AppResult<Unit> = result.also { calls += "accept $changeId" }

        override suspend fun revert(changeId: Long): AppResult<Unit> {
            calls += "revert $changeId"
            gate?.await()
            return result
        }

        override suspend fun restore(changeId: Long, kept: Boolean): AppResult<Unit> =
            result.also { calls += "restore $changeId kept=$kept" }

        override suspend fun acceptAll(upToId: Long): AppResult<Unit> = result.also { calls += "all up to $upToId" }
    }

    private val reviewer = FakeReviewer()
    private val canWrite = MutableStateFlow(true)
    private val online = MutableStateFlow(true)
    private val label = MutableStateFlow<String?>("Android app")

    @Before
    fun setUp() = Dispatchers.setMain(UnconfinedTestDispatcher())

    @After
    fun tearDown() = Dispatchers.resetMain()

    private fun TestScope.model(): ReviewActionsViewModel {
        val model = ReviewActionsViewModel(reviewer, canWrite, online, label)
        backgroundScope.launch { model.state.collect { } }
        runCurrent()
        return model
    }

    @Test
    fun `keep and undo carry the item's title to the toast`() = runTest {
        val model = model()
        model.onEvent(ReviewActionsEvent.Accept(1, "Pay rent"))
        assertEquals("Pay rent", (model.state.value.notice as ReviewNotice.Accepted).title)
        model.onEvent(ReviewActionsEvent.Revert(2, "Buy milk"))
        assertEquals("Buy milk", (model.state.value.notice as ReviewNotice.Reverted).title)
    }

    @Test
    fun `keeping one change can be undone and it waits again`() = runTest {
        val model = model()
        model.onEvent(ReviewActionsEvent.Accept(1, "Pay rent"))
        val kept = model.state.value.notice as ReviewNotice.Accepted
        assertEquals(listOf(1L), kept.changeIds)
        model.onEvent(ReviewActionsEvent.Restore(kept.changeIds, kept = true))
        assertEquals(listOf("accept 1", "restore 1 kept=true"), reviewer.calls)
        assertEquals(null, model.state.value.notice)
    }

    @Test
    fun `a change somebody else reviewed first offers no undo`() = runTest {
        reviewer.result = AppResult.Failure(AppError.AlreadyReviewed)
        val model = model()
        model.onEvent(ReviewActionsEvent.Accept(1, "Pay rent"))
        assertEquals(emptyList<Long>(), (model.state.value.notice as ReviewNotice.Accepted).changeIds)
        model.onEvent(ReviewActionsEvent.Revert(2, "Buy milk"))
        assertEquals(emptyList<Long>(), (model.state.value.notice as ReviewNotice.Reverted).changeIds)
    }

    @Test
    fun `an undo can be undone by putting the change back`() = runTest {
        val model = model()
        model.onEvent(ReviewActionsEvent.Revert(2, "Buy milk"))
        assertEquals(listOf(2L), (model.state.value.notice as ReviewNotice.Reverted).changeIds)
        model.onEvent(ReviewActionsEvent.Restore(listOf(2), kept = false))
        assertEquals(listOf("revert 2", "restore 2 kept=false"), reviewer.calls)
        assertEquals(null, model.state.value.notice)
    }

    @Test
    fun `accept revert and accept all each reach the server once and report`() = runTest {
        val model = model()
        model.onEvent(ReviewActionsEvent.Accept(1))
        assertTrue(model.state.value.notice is ReviewNotice.Accepted)
        model.onEvent(ReviewActionsEvent.Revert(2))
        assertTrue(model.state.value.notice is ReviewNotice.Reverted)
        model.onEvent(ReviewActionsEvent.AcceptAll(9))
        assertTrue(model.state.value.notice is ReviewNotice.AllAccepted)
        assertEquals(listOf("accept 1", "revert 2", "all up to 9"), reviewer.calls)
    }

    @Test
    fun `offline or view only nothing is sent and the notice says which`() = runTest {
        val model = model()
        online.value = false
        runCurrent()
        model.onEvent(ReviewActionsEvent.Accept(1))
        assertEquals(true, (model.state.value.notice as ReviewNotice.Unavailable).offline)
        online.value = true
        canWrite.value = false
        runCurrent()
        model.onEvent(ReviewActionsEvent.AcceptAll(9))
        assertEquals(false, (model.state.value.notice as ReviewNotice.Unavailable).offline)
        assertTrue(reviewer.calls.isEmpty())
    }

    @Test
    fun `already reviewed elsewhere reads as done not as an error`() = runTest {
        reviewer.result = AppResult.Failure(AppError.AlreadyReviewed)
        val model = model()
        model.onEvent(ReviewActionsEvent.Accept(1))
        assertTrue(model.state.value.notice is ReviewNotice.Accepted)
    }

    @Test
    fun `a revert the server refuses because the item changed is shown as a failure not as reverted`() = runTest {
        val refused = AppError.Conflict("title changed since this edit; revert it by hand")
        reviewer.result = AppResult.Failure(refused)
        val model = model()
        model.onEvent(ReviewActionsEvent.Revert(1))
        assertEquals(refused, (model.state.value.notice as ReviewNotice.Failed).error)
    }

    @Test
    fun `other failures are shown`() = runTest {
        reviewer.result = AppResult.Failure(AppError.NotFound)
        val model = model()
        model.onEvent(ReviewActionsEvent.Revert(1))
        assertEquals(AppError.NotFound, (model.state.value.notice as ReviewNotice.Failed).error)
    }

    @Test
    fun `the own key label is exposed so its changes are not offered for review`() = runTest {
        assertEquals("Android app", model().state.value.ownLabel)
    }

    @Test
    fun `a dimmed choice tapped while one is being sent says so, not that the key can only view`() = runTest {
        reviewer.gate = CompletableDeferred()
        val model = model()
        model.onEvent(ReviewActionsEvent.Revert(1, "Pay rent"))
        assertTrue(model.state.value.busy)
        model.onEvent(ReviewActionsEvent.TappedUnavailable)
        assertTrue(model.state.value.notice is ReviewNotice.Busy)
    }

    @Test
    fun `a second choice made while one is being sent is not sent and says so`() = runTest {
        val gate = CompletableDeferred<Unit>()
        reviewer.gate = gate
        val model = model()
        model.onEvent(ReviewActionsEvent.Revert(1, "Pay rent"))
        model.onEvent(ReviewActionsEvent.Accept(2, "Buy milk"))
        assertEquals(listOf("revert 1"), reviewer.calls)
        assertTrue(model.state.value.notice is ReviewNotice.Busy)
        gate.complete(Unit)
        runCurrent()
        assertEquals("Pay rent", (model.state.value.notice as ReviewNotice.Reverted).title)
    }
}
