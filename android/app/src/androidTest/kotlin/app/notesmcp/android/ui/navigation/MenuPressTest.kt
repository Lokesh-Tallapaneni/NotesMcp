package app.notesmcp.android.ui.navigation

import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.Column
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performTouchInput
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.components.NavEntry
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertNotEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A Menu row shows it was pressed, like every other tap target (MOB-006). */
@RunWith(AndroidJUnit4::class)
class MenuPressTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private fun colourAt(x: Float, y: Float): Int {
        val image = rule.onRoot().captureToImage()
        return image.toPixelMap()[x.toInt(), y.toInt()].toArgb()
    }

    private val upcoming = NavEntry("upcoming", "Upcoming", R.drawable.ic_upcoming)

    @Test
    fun aPressedMenuRowIsTinted() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                Column {
                    MenuSheetContent(
                        groups = listOf(MenuSection(null, listOf(upcoming))),
                        pinned = NavEntry("settings", "Settings", R.drawable.ic_settings),
                        selectedKey = "today",
                        onSelect = {}
                    )
                }
            }
        }
        val row = rule.onNodeWithText("Upcoming").fetchSemanticsNode().boundsInRoot
        // The label fills the row (weight 1), so its centre is row background, not a letter.
        val x = row.center.x
        val y = row.center.y
        val resting = colourAt(x, y)
        rule.mainClock.autoAdvance = false
        rule.onNodeWithText("Upcoming").performTouchInput { down(center) }
        rule.mainClock.advanceTimeBy(PRESS_SETTLE_MS)
        assertNotEquals(resting, colourAt(x, y))
    }

    private companion object {
        const val PRESS_SETTLE_MS = 400L
    }
}
