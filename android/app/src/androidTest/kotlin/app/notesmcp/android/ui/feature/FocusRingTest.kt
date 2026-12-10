package app.notesmcp.android.ui.feature

import androidx.activity.ComponentActivity
import androidx.compose.foundation.interaction.FocusInteraction
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.ui.Modifier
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

@RunWith(AndroidJUnit4::class)
class FocusRingTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private val source = MutableInteractionSource()
    private var accent = 0

    private fun show(showFocusRing: Boolean) {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                accent = AppTheme.colors.accent.toArgb()
                TouchTarget(
                    onClick = {},
                    modifier = Modifier.testTag(TARGET),
                    interactionSource = source,
                    showFocusRing = showFocusRing
                ) { Box(Modifier.size(48.dp)) }
            }
        }
    }

    private fun edgePixel(): Int {
        val image = rule.onNodeWithTag(TARGET).captureToImage()
        return image.toPixelMap()[image.width / 2, 1].toArgb()
    }

    private fun focus() {
        runBlocking { source.emit(FocusInteraction.Focus()) }
        rule.waitForIdle()
    }

    @Test
    fun aFocusedTapTargetShowsTheAccentRing() {
        show(showFocusRing = true)
        focus()
        assertEquals(accent, edgePixel())
    }

    @Test
    fun anUnfocusedTapTargetShowsNoRing() {
        show(showFocusRing = true)
        rule.waitForIdle()
        assertNotEquals(accent, edgePixel())
    }

    @Test
    fun aCallerThatDrawsItsOwnRingGetsNoSecondOne() {
        show(showFocusRing = false)
        focus()
        assertNotEquals(accent, edgePixel())
    }
}
