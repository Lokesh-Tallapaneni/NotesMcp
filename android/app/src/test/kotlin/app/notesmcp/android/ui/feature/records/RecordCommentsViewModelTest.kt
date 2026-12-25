package app.notesmcp.android.ui.feature.records

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.RecordCommentChange
import app.notesmcp.android.data.repository.RecordComments
import app.notesmcp.android.domain.model.ItemComment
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
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class RecordCommentsViewModelTest {
    private class FakeComments : RecordComments {
        var thread = listOf(ItemComment("You", "Called", "2026-12-10T09:00:00Z", id = "c1", editable = true))
        var refusal: AppError? = null
        var problem: AppError? = null
        var answer: AppResult<Unit> = AppResult.Success(Unit)
        val applied = mutableListOf<RecordCommentChange>()

        /** Holds back the answer to the next read, which still answers what was stored when it was asked. */
        var slow: CompletableDeferred<Unit>? = null

        override suspend fun list(recordId: String): AppResult<List<ItemComment>> {
            val answer = problem?.let { AppResult.Failure(it) } ?: AppResult.Success(thread)
            slow?.also { slow = null }?.await()
            return answer
        }

        override fun unavailable(): AppError? = refusal

        override suspend fun apply(recordId: String, change: RecordCommentChange): AppResult<Unit> {
            applied += change
            return refusal?.let { AppResult.Failure(it) } ?: answer
        }
    }

    private val fake = FakeComments()
    private val canWrite = MutableStateFlow(true)
    private val online = MutableStateFlow(true)

    private fun TestScope.model(): RecordCommentsViewModel {
        val model = RecordCommentsViewModel(fake, "r1", canWrite, online)
        backgroundScope.launch { model.state.collect { } }
        runCurrent()
        return model
    }

    @Before
    fun setUp() {
        Dispatchers.setMain(UnconfinedTestDispatcher())
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun `the thread is read when the page opens`() = runTest {
        val vm = model()
        assertEquals(listOf("Called"), vm.state.value.comments.map { it.body })
        assertTrue(vm.state.value.canWrite)
    }

    @Test
    fun `a slow read never replaces what a newer one showed`() = runTest {
        val vm = model()
        val held = CompletableDeferred<Unit>()
        fake.slow = held
        vm.reload()
        fake.thread = fake.thread.map { it.copy(body = "Called twice") }
        vm.reload()
        runCurrent()
        held.complete(Unit)
        runCurrent()
        assertEquals(listOf("Called twice"), vm.state.value.comments.map { it.body })
    }

    @Test
    fun `a delete says so and its undo restores the comment`() = runTest {
        val vm = model()
        vm.change(RecordCommentChange.Delete("c1"))
        val done = vm.state.value.notice as RecordCommentNotice.Done
        assertEquals(RecordCommentChange.Restore("c1"), done.undo)
        vm.undo(done.id)
        assertEquals(listOf(RecordCommentChange.Delete("c1"), RecordCommentChange.Restore("c1")), fake.applied)
    }

    @Test
    fun `a refused change names why and the thread is read again`() = runTest {
        val vm = model()
        fake.answer = AppResult.Failure(AppError.Refused("not_comment_author", "Not yours"))
        fake.thread = emptyList()
        vm.change(RecordCommentChange.Edit("c1", "new", "old"))
        val failed = vm.state.value.notice as RecordCommentNotice.Failed
        assertEquals(AppError.Refused("not_comment_author", "Not yours"), failed.error)
        assertTrue(vm.state.value.comments.isEmpty())
    }

    @Test
    fun `offline the buttons are off and a tap says why`() = runTest {
        online.value = false
        fake.refusal = AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE)
        val vm = model()
        assertTrue(!vm.state.value.canWrite)
        vm.explain()
        val failed = vm.state.value.notice as RecordCommentNotice.Failed
        vm.dismissNotice(failed.id)
        assertNull(vm.state.value.notice)
    }

    @Test
    fun `an added comment has no undo and an edit puts the old text back`() {
        assertNull(RecordCommentChange.Add("hi").inverse())
        assertEquals(
            RecordCommentChange.Edit("c1", "old", "new"),
            RecordCommentChange.Edit("c1", "new", "old").inverse()
        )
    }

    @Test
    fun `a record opened offline can be changed once the connection is back`() = runTest {
        online.value = false
        fake.problem = AppError.Offline
        val vm = model()
        assertFalse(vm.state.value.canWrite)
        online.value = true
        runCurrent()
        assertTrue(vm.state.value.canWrite)
    }

    @Test
    fun `losing the connection or the right to write turns the buttons off`() = runTest {
        val vm = model()
        online.value = false
        runCurrent()
        assertFalse(vm.state.value.canWrite)
        online.value = true
        canWrite.value = false
        runCurrent()
        assertFalse(vm.state.value.canWrite)
    }

    @Test
    fun `a thread that could not be read says why until a retry reads it`() = runTest {
        fake.problem = AppError.ServerNotAnswering
        val vm = model()
        assertEquals(AppError.ServerNotAnswering, vm.state.value.error)
        fake.problem = null
        vm.reload()
        runCurrent()
        assertNull(vm.state.value.error)
        assertEquals(listOf("Called"), vm.state.value.comments.map { it.body })
    }
}
