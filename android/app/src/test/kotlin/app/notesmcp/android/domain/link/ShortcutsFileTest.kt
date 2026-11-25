package app.notesmcp.android.domain.link

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** The launcher shortcuts may only open screens the app agrees to open from a link. */
class ShortcutsFileTest {
    private val xml = File("src/main/res/xml/shortcuts.xml").readText()

    @Test
    fun `every go link in the shortcuts file is accepted by the parser`() {
        val links = Regex("notesmcp://go/[a-z]+").findAll(xml).map { it.value }.toList()
        assertEquals(listOf("today", "inbox", "search"), links.map { it.substringAfterLast('/') })
        links.forEach { assertTrue("$it is refused", DeepLink.parse(it) is DeepLink.Go) }
    }

    @Test
    fun `the new item shortcut is still there and no more than four shortcuts exist`() {
        assertTrue(xml.contains("action.NEW_ITEM"))
        assertTrue("Android shows at most four static shortcuts", Regex("<shortcut\b").findAll(xml).count() <= 4)
    }
}
