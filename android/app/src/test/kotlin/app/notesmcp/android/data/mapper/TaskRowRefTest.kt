package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.dto.TaskRowDto
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** Upcoming, Inbox and a project's tasks read rows through this mapper, so they show the task's ref too. */
class TaskRowRefTest {
    private fun row(ref: String?) =
        TaskRowDto(id = "t1", title = "Pay rent", status = "open", source = "local", ref = ref)

    @Test
    fun `a task row keeps its ref`() {
        assertEquals("#12", row("#12").toTaskSummary().ref)
    }

    @Test
    fun `a task row without a ref has none`() {
        assertNull(row(null).toTaskSummary().ref)
    }
}
