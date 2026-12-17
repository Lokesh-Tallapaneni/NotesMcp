package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.ChatMember
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class FolderNameTest {
    @Test
    fun aFolderIsNamedByItsLastPartOnEitherSlash() {
        assertEquals("TestC", folderName("D:\\work\\projects\\TestC"))
        assertEquals("launch", folderName("/srv/work/launch/"))
    }

    @Test
    fun aLongFolderShowsItsLastTwoPartsAsTheWebDoes() {
        assertEquals("…/projects/TestC", shortFolder("D:\\work\\projects\\TestC"))
        assertEquals("…/work/api", shortFolder("/opt/data/work/api"))
        assertEquals("/srv/api", shortFolder("/srv/api"))
        assertEquals("", shortFolder(null))
    }

    @Test
    fun anAgentWithoutAFolderHasNoName() {
        assertEquals("", folderName(null))
        assertEquals("", folderName(""))
    }

    @Test
    fun theDetailsListEachAgentsWholeFolder() {
        fun member(name: String, workdir: String?) = ChatMember("p", name, null, null, null, workdir)
        val members = listOf(member("Planner", "C:\\work\\TestC"), member("Far", null), member("Coder", " "))
        assertEquals(listOf("Planner" to "C:\\work\\TestC"), folderPaths(members))
    }

    @Test
    fun aChatWritesEachOfItsWholeFoldersOnce() {
        fun member(workdir: String?) = ChatMember("p", "n", null, null, null, workdir)
        val members = listOf(member("C:/w/planner"), member(null), member("D:\\x\\builder"), member("C:/w/planner"))
        assertEquals("C:/w/planner, D:\\x\\builder", chatFolders(members))
    }

    @Test
    fun aGroupCountsOnlyTheAgentsNotesMcpRuns() {
        fun member(state: AgentState?) = ChatMember("p", "n", null, state, null)
        val members = listOf(
            member(AgentState.IDLE),
            member(AgentState.WORKING),
            member(AgentState.STOPPED),
            member(null)
        )
        assertEquals(2 to 3, runningCount(members))
        assertNull(runningCount(listOf(member(null))))
    }
}
