package app.notesmcp.android.ui.feature

import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.hapticfeedback.HapticFeedback
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performTouchInput
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.settings.SwipeAction
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.SwipeRow
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Crossing a swipe's trigger point ticks once, so the person knows letting go will act (MOB-019). */
@RunWith(AndroidJUnit4::class)
class SwipeTriggerFeedbackTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private val ticks = mutableListOf<HapticFeedbackType>()
    private val fired = mutableListOf<SwipeAction>()

    private fun show() {
        val haptics = object : HapticFeedback {
            override fun performHapticFeedback(hapticFeedbackType: HapticFeedbackType) {
                ticks += hapticFeedbackType
            }
        }
        rule.setContent {
            CompositionLocalProvider(LocalHapticFeedback provides haptics) {
                AppTheme(dark = false, reduceMotion = true) {
                    SwipeRow(SwipeAction.COMPLETE, SwipeAction.NONE, true, onSwipe = { fired += it }) {
                        AppText("Call Sam", Modifier.fillMaxWidth().testTag("row"))
                    }
                }
            }
        }
    }

    @Test
    fun aDragShortOfTheTriggerNeitherTicksNorActs() {
        show()
        rule.onNodeWithTag("row").performTouchInput {
            down(centerLeft)
            moveBy(Offset(width * SHORT, 0f))
            up()
        }
        rule.waitForIdle()
        assertEquals(0, ticks.size)
        assertEquals(emptyList<SwipeAction>(), fired)
    }

    @Test
    fun crossingTheTriggerTicksOnceAndLettingGoActsOnce() {
        show()
        rule.onNodeWithTag("row").performTouchInput {
            down(centerLeft)
            repeat(STEPS) { moveBy(Offset(width * FAR / STEPS, 0f)) }
        }
        rule.waitForIdle()
        assertEquals(1, ticks.size)
        rule.onNodeWithTag("row").performTouchInput { up() }
        rule.waitForIdle()
        assertEquals(1, ticks.size)
        assertEquals(listOf(SwipeAction.COMPLETE), fired)
    }

    private companion object {
        const val SHORT = 0.15f
        const val FAR = 0.7f
        const val STEPS = 12
    }
}
