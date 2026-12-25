package app.notesmcp.android.ui.feature.item

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class MoreSheetIconsTest {
    // The More sheet's actions live in ItemMoreSheet.kt since it was split out of ItemActionBar.kt.
    private val source = File("src/main/kotlin/app/notesmcp/android/ui/feature/item/ItemMoreSheet.kt").readText()

    /** The icon of each action in the More sheet, from its MenuItem line. */
    private val pattern = Regex("""MenuItem\([\s\S]*?R\.drawable\.(ic_\w+)""")
    private val icons = pattern.findAll(source).map { it.groupValues[1] }.toList()

    @Test
    fun `the More sheet lists its actions`() {
        assertTrue("found ${icons.size} actions", icons.size >= 9)
    }

    @Test
    fun `no two actions in the More sheet share an icon`() {
        val repeated = icons.groupBy { it }.filterValues { it.size > 1 }.keys
        assertEquals("shared icons: $repeated", emptySet<String>(), repeated)
    }
}
