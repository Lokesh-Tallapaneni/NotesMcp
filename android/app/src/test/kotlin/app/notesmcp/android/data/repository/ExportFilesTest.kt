package app.notesmcp.android.data.repository

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class ExportFilesTest {
    @get:Rule
    val tmp = TemporaryFolder()

    private val now = System.currentTimeMillis()

    @Test
    fun twoExportsWithTheSameNameNeverShareAFile() {
        // A share still holding a read grant on the first file must not see the second export.
        val folder = tmp.newFolder("exports")
        val first = ExportFiles.fresh(folder, "chat-plan-2026-12-15.md", now)
        first.writeText("first")
        val second = ExportFiles.fresh(folder, "chat-plan-2026-12-15.md", now)
        second.writeText("second")
        assertNotEquals(first, second)
        assertEquals("first", first.readText())
        assertEquals("chat-plan-2026-12-15.md", second.name)
        assertEquals(folder, second.parentFile!!.parentFile)
    }

    @Test
    fun exportsOlderThanADayAreCleared() {
        val folder = tmp.newFolder("exports")
        val old = ExportFiles.fresh(folder, "a.md", now).apply { writeText("a") }
        old.parentFile!!.setLastModified(now - ExportFiles.KEEP_MS - 1)
        val loose = File(folder, "from-an-older-app.md").apply { writeText("b") }
        loose.setLastModified(now - ExportFiles.KEEP_MS - 1)
        val recent = ExportFiles.fresh(folder, "b.md", now - 1000).apply { writeText("b") }
        recent.parentFile!!.setLastModified(now - 1000)
        ExportFiles.fresh(folder, "c.md", now)
        assertFalse(old.exists())
        assertFalse(loose.exists())
        assertTrue(recent.exists())
    }
}
