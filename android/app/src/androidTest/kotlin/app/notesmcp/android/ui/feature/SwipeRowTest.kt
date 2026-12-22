package app.notesmcp.android.ui.feature

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.getOrNull
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipeLeft
import androidx.compose.ui.test.swipeRight
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.settings.SwipeAction
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.SwipeRow
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A swipe past the threshold fires its action once per direction; a disabled row ignores it; TalkBack gets actions. */
@RunWith(AndroidJUnit4::class)
class SwipeRowTest {
    @get:Rule
    val rule = createComposeRule()

    private fun show(enabled: Boolean, start: SwipeAction, end: SwipeAction, fired: MutableList<SwipeAction>) {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                SwipeRow(start, end, enabled, onSwipe = { fired += it }, modifier = Modifier.testTag("swipe")) {
                    AppText("Call Sam", Modifier.fillMaxWidth().testTag("row"))
                }
            }
        }
    }

    @Test
    fun swipingRightRunsTheStartActionAndLeftTheEndAction() {
        val fired = mutableListOf<SwipeAction>()
        show(true, SwipeAction.COMPLETE, SwipeAction.SNOOZE_TOMORROW, fired)
        rule.onNodeWithTag("row").performTouchInput { swipeRight() }
        rule.onNodeWithTag("row").performTouchInput { swipeLeft() }
        rule.waitForIdle()
        assertEquals(listOf(SwipeAction.COMPLETE, SwipeAction.SNOOZE_TOMORROW), fired)
    }

    @Test
    fun aDisabledRowIgnoresSwipes() {
        val fired = mutableListOf<SwipeAction>()
        show(false, SwipeAction.COMPLETE, SwipeAction.ARCHIVE, fired)
        rule.onNodeWithTag("row").performTouchInput { swipeRight() }
        rule.waitForIdle()
        assertTrue(fired.isEmpty())
    }

    @Test
    fun aDirectionSetToNothingDoesNothing() {
        val fired = mutableListOf<SwipeAction>()
        show(true, SwipeAction.NONE, SwipeAction.ARCHIVE, fired)
        rule.onNodeWithTag("row").performTouchInput { swipeRight() }
        rule.waitForIdle()
        assertTrue(fired.isEmpty())
    }

    @Test
    fun theSameActionsAreOfferedToAScreenReader() {
        val fired = mutableListOf<SwipeAction>()
        show(true, SwipeAction.COMPLETE, SwipeAction.ARCHIVE, fired)
        val actions = rule.onNodeWithTag("swipe").fetchSemanticsNode().config
            .getOrNull(SemanticsActions.CustomActions).orEmpty()
        // TalkBack reads the same words the swipe shows, not the enum names.
        assertEquals(listOf("Complete", "Archive"), actions.map { it.label })
        actions.first().action()
        assertEquals(listOf(SwipeAction.COMPLETE), fired)
    }

    @Test
    fun aRowAtRestIsNotPaintedSoItSitsOnThePageLikeEveryOtherRow() {
        var page = androidx.compose.ui.graphics.Color.Unspecified
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                page = AppTheme.colors.bg
                androidx.compose.foundation.layout.Box(
                    Modifier.background(AppTheme.colors.bg).testTag("page")
                ) {
                    SwipeRow(SwipeAction.COMPLETE, SwipeAction.ARCHIVE, true, onSwipe = {}) {
                        AppText(" ", Modifier.fillMaxWidth())
                    }
                }
            }
        }
        val pixels = rule.onNodeWithTag("page").captureToImage().toPixelMap()
        // Was the surface colour (white) on the grey page: a band under every task list.
        val drawn = pixels[pixels.width / 2, pixels.height / 2]
        assertTrue("row drawn $drawn on page $page", kotlin.math.abs(drawn.red - page.red) < 0.01f)
    }
}
