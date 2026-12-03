package app.notesmcp.android.ui.feature

import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.getBoundsInRoot
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.width
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ConfirmDialog
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.revealFromEnd
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

private const val BAR = "search-bar"

/** Dialogs close through their exit and report it; the search bar opens from the icon side. */
@RunWith(AndroidJUnit4::class)
class PopupMotionTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    @After
    fun resumeTheClock() {
        rule.mainClock.autoAdvance = true
    }

    private var open by mutableStateOf(true)
    private val dismissals = mutableListOf<String>()

    private fun showDialog(reduceMotion: Boolean) {
        open = true
        rule.setContent {
            AppTheme(dark = false, reduceMotion = reduceMotion) {
                if (open) {
                    ConfirmDialog(
                        title = "Delete it?",
                        message = "This cannot be undone.",
                        confirmLabel = "Delete",
                        onConfirm = {
                            dismissals += "confirm"
                            open = false
                        },
                        onDismiss = {
                            dismissals += "dismiss"
                            open = false
                        }
                    )
                }
            }
        }
    }

    @Test
    fun aDialogAppearsWithItsContent() {
        showDialog(reduceMotion = false)
        rule.waitForIdle()
        rule.onNodeWithText("Delete it?").assertIsDisplayed()
        rule.onNodeWithText("Cancel").assertIsDisplayed()
    }

    @Test
    fun cancelPlaysTheExitAndThenReportsTheDismissal() {
        showDialog(reduceMotion = false)
        rule.waitForIdle()
        rule.onNodeWithText("Cancel").performClick()
        rule.waitUntil(timeoutMillis = 3000) { dismissals.isNotEmpty() }
        assertEquals(listOf("dismiss"), dismissals)
        rule.waitForIdle()
        rule.onNodeWithText("Delete it?").assertDoesNotExist()
    }

    @Test
    fun confirmStillActsAtOnce() {
        showDialog(reduceMotion = true)
        rule.waitForIdle()
        rule.onNodeWithText("Delete").performClick()
        rule.waitForIdle()
        assertEquals(listOf("confirm"), dismissals)
    }

    private fun showBar(reduceMotion: Boolean) {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = reduceMotion) {
                AppText("Search things", Modifier.fillMaxWidth().revealFromEnd().padding(16.dp).testTag(BAR))
            }
        }
    }

    @Test
    fun theSearchBarOpensFromTheIconSideAndEndsFullWidth() {
        rule.mainClock.autoAdvance = false
        showBar(reduceMotion = false)
        rule.mainClock.advanceTimeByFrame()
        val early = rule.onNodeWithTag(BAR).getBoundsInRoot().width
        rule.mainClock.autoAdvance = true
        rule.waitForIdle()
        val full = rule.onNodeWithTag(BAR).getBoundsInRoot().width
        assertTrue("narrower at the start: $early < $full", early.value < full.value * 0.9f)
    }

    @Test
    fun theSearchBarIsFullAtOnceWhenMotionIsReduced() {
        rule.mainClock.autoAdvance = false
        showBar(reduceMotion = true)
        rule.mainClock.advanceTimeByFrame()
        val early = rule.onNodeWithTag(BAR).getBoundsInRoot().width
        rule.mainClock.autoAdvance = true
        rule.waitForIdle()
        val full = rule.onNodeWithTag(BAR).getBoundsInRoot().width
        assertEquals(full.value, early.value, 1f)
    }
}
