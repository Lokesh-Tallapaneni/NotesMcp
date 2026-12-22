package app.notesmcp.android.ui.feature.lists

import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import org.junit.Assert.assertEquals
import org.junit.Test

/** A read mark that fails must not leave every later mark waiting behind it (unread dots stuck until reopened). */
class ReadMarksTest {
    @Test
    fun `a mark that throws does not block the next one`() {
        var calls = 0
        // Like viewModelScope: a supervisor, so one failed mark does not cancel the scope.
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Unconfined + CoroutineExceptionHandler { _, _ -> })
        val marks = ReadMarks(scope) {
            calls++
            if (calls == 1) error("server went away")
        }
        marks.request()
        marks.request()
        assertEquals(2, calls)
    }
}
