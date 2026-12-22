package app.notesmcp.android.ui.feature

import androidx.activity.ComponentActivity
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.PressInteraction
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.TouchTarget
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

private const val TARGET = "target"

/** Every tap target shows it was pressed, so a tap on a slow network never looks ignored (MOB-006). */
@RunWith(AndroidJUnit4::class)
class PressFeedbackTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private val source = MutableInteractionSource()

    private fun show(pressFeedback: Boolean = true) {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                TouchTarget(
                    onClick = {},
                    modifier = Modifier.testTag(TARGET),
                    interactionSource = source,
                    showFocusRing = false,
                    pressFeedback = pressFeedback
                ) { Box(Modifier.size(48.dp)) }
            }
        }
    }

    private fun centrePixel(): Int {
        val image = rule.onNodeWithTag(TARGET).captureToImage()
        return image.toPixelMap()[image.width / 2, image.height / 2].toArgb()
    }

    private fun press() {
        runBlocking { source.emit(PressInteraction.Press(Offset.Zero)) }
        rule.mainClock.advanceTimeBy(PRESS_SETTLE_MS)
        rule.waitForIdle()
    }

    @Test
    fun aPressedTargetIsTinted() {
        show()
        val resting = centrePixel()
        press()
        assertNotEquals(resting, centrePixel())
    }

    @Test
    fun aControlThatDrawsItsOwnPressLeavesTheTargetUntinted() {
        show(pressFeedback = false)
        val resting = centrePixel()
        press()
        assertEquals(resting, centrePixel())
    }

    private companion object {
        const val PRESS_SETTLE_MS = 400L
    }
}
