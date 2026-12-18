package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.mapper.toEntity
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.dto.NavCountsDto
import app.notesmcp.android.data.remote.dto.TaskListDto
import app.notesmcp.android.data.remote.dto.TaskRowDto
import app.notesmcp.android.domain.model.InboxTasks
import app.notesmcp.android.task
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Test

/** The phone's Inbox is the web's: tasks with no project and no date, its badge the server's unsorted count. */
class InboxTasksTest {
    private fun row(id: String) = TaskRowDto(id, id, "open", source = "local")

    private val pages = mapOf(
        null to TaskListDto(listOf(row("c"), row("b")), total = 3, nextCursor = "p2"),
        "p2" to TaskListDto(listOf(row("a")))
    )

    @Test
    fun `task pages join in order, keeping the first total and the last cursor`() = runTest {
        val one = collectTaskPages(1) { AppResult.Success(pages.getValue(it)) } as AppResult.Success
        assertEquals(listOf("c", "b"), one.value.tasks.map { it.id })
        assertEquals("p2", one.value.nextCursor)
        val all = collectTaskPages(5) { AppResult.Success(pages.getValue(it)) } as AppResult.Success
        assertEquals(listOf("c", "b", "a"), all.value.tasks.map { it.id })
        assertEquals(3, all.value.total)
        assertEquals(null, all.value.nextCursor)
    }

    @Test
    fun `load more names only the tasks the server still holds`() {
        val two = listOf(task("a"), task("b"))
        assertEquals(3, InboxTasks(two, total = 5, more = true).left)
        assertEquals(0, InboxTasks(two, total = 5, more = false).left)
    }

    @Test
    fun `the Inbox badge is the server's unsorted count, not a mix of changes and due tasks`() {
        val json = """{"unsorted": 4, "review": 2, "tasks": 9, "notes": 1, "today": 3, "sources_attention": 1}"""
        val counts = ApiClient.defaultJson.decodeFromString(NavCountsDto.serializer(), json).toEntity()
        assertEquals(4, counts.inbox)
        assertEquals(2, counts.review)
    }
}
