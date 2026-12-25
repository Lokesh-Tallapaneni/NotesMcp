package app.notesmcp.android.ui.feature.records

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.lazy.LazyItemScope
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.ui.common.CommentThreadActions
import app.notesmcp.android.ui.common.ThreadProblem
import app.notesmcp.android.ui.common.commentThread
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** A record's comments that could not be read are said on the page, and pulling the page down reads them again. */
class RecordCommentsShownTest {
    @OptIn(ExperimentalFoundationApi::class)
    private class KeyRecorder : LazyListScope {
        val keys = mutableListOf<Any?>()

        override fun item(key: Any?, contentType: Any?, content: @Composable LazyItemScope.() -> Unit) {
            keys += key
        }

        override fun items(
            count: Int,
            key: ((index: Int) -> Any)?,
            contentType: (index: Int) -> Any?,
            itemContent: @Composable LazyItemScope.(index: Int) -> Unit
        ) {
            repeat(count) { keys += key?.invoke(it) }
        }

        override fun stickyHeader(key: Any?, contentType: Any?, content: @Composable LazyItemScope.() -> Unit) {
            keys += key
        }
    }

    private val actions = CommentThreadActions(true, {}, {}, {}, {})

    private fun keys(problem: ThreadProblem?) =
        KeyRecorder().apply { commentThread("c", emptyList(), actions, problem) }.keys

    @Test
    fun `a thread that could not be read has a line of its own`() {
        assertEquals(listOf("c-error", "c-add"), keys(ThreadProblem(AppError.ServerNotAnswering) {}))
        assertEquals(listOf("c-add"), keys(null))
    }

    @Test
    fun `the record page shows the problem and reads the thread again on a pull`() {
        val page = File("src/main/kotlin/app/notesmcp/android/ui/feature/records/RecordsScreens.kt").readText()
            .substringAfter("fun RecordRoute(").substringBefore("private fun LazyListScope.recordLinks(")
        assertTrue("the thread's error is not shown", "ThreadProblem(it, comments::reload)" in page)
        assertTrue("a pull does not read the thread", "alsoRefresh = " in page)
    }
}
