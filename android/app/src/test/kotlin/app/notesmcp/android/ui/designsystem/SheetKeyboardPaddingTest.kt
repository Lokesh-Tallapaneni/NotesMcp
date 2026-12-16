package app.notesmcp.android.ui.designsystem

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * BottomSheet pads its own surface for the keyboard. A caller that adds `imePadding()` as well pads twice: the outer
 * padding is transparent, so the list shows through above the keyboard and the sheet's last buttons are cut off.
 */
class SheetKeyboardPaddingTest {
    @Test
    fun `no sheet adds its own keyboard padding`() {
        val doubled = File("src/main/kotlin").walkTopDown()
            .filter { it.extension == "kt" }
            .filter { file -> file.readLines().any { "BottomSheet(" in it && "imePadding" in it } }
            .map { it.name }
            .toList()
        assertEquals(emptyList<String>(), doubled)
    }
}
