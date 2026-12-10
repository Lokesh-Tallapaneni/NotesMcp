package app.notesmcp.android.ui.feature.records

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.RecordCommentChange
import app.notesmcp.android.data.repository.RecordComments
import app.notesmcp.android.domain.model.ItemComment
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class RecordCommentsViewModelTest {
    private class FakeComments : RecordComments {
        var thread = listOf(ItemComment("You", "Called", "2026-12-10T09:00:00Z", id = "c1", editable = true))
        var refusal: AppError? = null
        var answer: AppResult<Unit> = AppResult.Success(Unit)
        val applied = mutableListOf<RecordCommentChange>()

        override suspend fun list(recordId: String): AppResult<List<ItemComment>> = AppResult.Success(thread)

        override fun unavailable(): AppError? = refusal

        override suspend fun apply(recordId: String, change: RecordCommentChange): AppResult<Unit> {
            applied += change
            return refusal?.let { AppResult.Failure(it) } ?: answer
        }
    }

    private val fake = FakeComments()

    @Before
    fun setUp() {
        Dispatchers.setMain(UnconfinedTestDispatcher())
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun `the thread is read when the page opens`() {
        val vm = RecordCommentsViewModel(fake, "r1")
        assertEquals(listOf("Called"), vm.state.value.comments.map { it.body })
        assertTrue(vm.state.value.canWrite)
    }

    @Test
    fun `a delete says so and its undo restores the comment`() {
        val vm = RecordCommentsViewModel(fake, "r1")
        vm.change(RecordCommentChange.Delete("c1"))
        val done = vm.state.value.notice as RecordCommentNotice.Done
        assertEquals(RecordCommentChange.Restore("c1"), done.undo)
        vm.undo(done.id)
        assertEquals(listOf(RecordCommentChange.Delete("c1"), RecordCommentChange.Restore("c1")), fake.applied)
    }

    @Test
    fun `a refused change names why and the thread is read again`() {
        val vm = RecordCommentsViewModel(fake, "r1")
        fake.answer = AppResult.Failure(AppError.Refused("not_comment_author", "Not yours"))
        fake.thread = emptyList()
        vm.change(RecordCommentChange.Edit("c1", "new", "old"))
        val failed = vm.state.value.notice as RecordCommentNotice.Failed
        assertEquals(AppError.Refused("not_comment_author", "Not yours"), failed.error)
        assertTrue(vm.state.value.comments.isEmpty())
    }

    @Test
    fun `offline the buttons are off and a tap says why`() {
        fake.refusal = AppError.NotAllowed(AppError.NotAllowed.Reason.OFFLINE)
        val vm = RecordCommentsViewModel(fake, "r1")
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
}
