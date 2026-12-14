package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.ChatMember
import org.junit.Assert.assertEquals
import org.junit.Test

class FolderNameTest {
    @Test
    fun aFolderIsNamedByItsLastPartOnEitherSlash() {
        assertEquals("TestC", folderName("D:\\work\\projects\\TestC"))
        assertEquals("launch", folderName("/srv/work/launch/"))
    }

    @Test
    fun anAgentWithoutAFolderHasNoName() {
        assertEquals("", folderName(null))
        assertEquals("", folderName(""))
    }

    @Test
    fun aChatNamesEachOfItsFoldersOnce() {
        fun member(workdir: String?) = ChatMember("p", "n", null, null, null, workdir)
        val members = listOf(member("C:/w/planner"), member(null), member("D:\\x\\builder"), member("/y/planner"))
        assertEquals("builder, planner", chatFolders(members))
    }
}
