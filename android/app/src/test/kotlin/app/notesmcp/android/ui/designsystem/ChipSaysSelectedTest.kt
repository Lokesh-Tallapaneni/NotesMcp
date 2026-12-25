package app.notesmcp.android.ui.designsystem

import java.io.File
import org.junit.Assert.assertTrue
import org.junit.Test

/** A chosen chip is filled, and a screen reader hears it: the fill alone would say it by colour only. */
class ChipSaysSelectedTest {
    private val chip = File("src/main/kotlin/app/notesmcp/android/ui/designsystem/components/Surfaces.kt").readText()
        .substringAfter("fun Chip(").substringBefore("private val REMOVE_ICON")

    @Test
    fun `a tappable chip passes selected to its touch target`() {
        assertTrue("selected = selected" in chip.substringAfter("TouchTarget(").substringBefore(") {"))
    }

    @Test
    fun `a chip that is not a choice says nothing about being selected`() {
        assertTrue("selected: Boolean? = null" in chip)
    }
}
