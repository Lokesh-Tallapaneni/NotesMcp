package app.notesmcp.android.domain.task

import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.edit.inverse
import app.notesmcp.android.task
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class TaskBoardTest {
    private val todo = task("a")
    private val doing = task("b", tags = listOf("Doing"))
    private val done = task("c", done = true)
    private val doneWhileDoing = task("d", done = true, tags = listOf("doing"))
    private val synced = task("e").copy(source = "github")

    @Test
    fun `a done task is Done even when it still carries the doing tag`() {
        val columns = TaskBoard.split(listOf(todo, doing, done, doneWhileDoing))
        assertEquals(listOf(todo), columns[BoardColumn.TODO])
        assertEquals(listOf(doing), columns[BoardColumn.DOING])
        assertEquals(listOf(done, doneWhileDoing), columns[BoardColumn.DONE])
    }

    @Test
    fun `completing and reopening alone are the plain actions, so they can wait offline`() {
        assertEquals(ItemAction.Complete(), TaskBoard.moveTo(todo, BoardColumn.DONE))
        assertEquals(ItemAction.Reopen, TaskBoard.moveTo(done, BoardColumn.TODO))
        assertEquals(ItemAction.Reopen, TaskBoard.moveTo(doneWhileDoing, BoardColumn.DOING))
    }

    @Test
    fun `Doing is a tag on a local task and a label on a synced one`() {
        assertEquals(ItemAction.BoardMove(null, true, label = false), TaskBoard.moveTo(todo, BoardColumn.DOING))
        assertEquals(ItemAction.BoardMove(null, true, label = true), TaskBoard.moveTo(synced, BoardColumn.DOING))
    }

    @Test
    fun `leaving Doing drops the tag, and finishing it keeps the tag as the web does`() {
        assertEquals(ItemAction.BoardMove(null, false, label = false), TaskBoard.moveTo(doing, BoardColumn.TODO))
        assertEquals(ItemAction.Complete(), TaskBoard.moveTo(doing, BoardColumn.DONE))
        assertEquals(
            ItemAction.BoardMove(false, false, label = false),
            TaskBoard.moveTo(doneWhileDoing, BoardColumn.TODO)
        )
        assertEquals(ItemAction.BoardMove(false, true, label = false), TaskBoard.moveTo(done, BoardColumn.DOING))
    }

    @Test
    fun `a move to the column it is in changes nothing`() {
        assertNull(TaskBoard.moveTo(doing, BoardColumn.DOING))
    }

    @Test
    fun `Undo of a board move turns each part around`() {
        assertEquals(
            ItemAction.BoardMove(true, true, label = true),
            ItemAction.BoardMove(false, false, label = true).inverse()
        )
        assertEquals(
            ItemAction.BoardMove(null, false, label = false),
            ItemAction.BoardMove(null, true, label = false).inverse()
        )
    }

    @Test
    fun `a saved view keeps the board`() {
        val query = TaskQuery(group = TaskGroup.STATUS, board = true)
        assertEquals("board", SavedViews.stateOf(query)["layout"])
        assertEquals(query, SavedViews.queryOf(SavedViews.stateOf(query)))
        assertEquals(false, TaskQuery(board = true).onBoard)
    }
}
