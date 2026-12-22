package app.notesmcp.android.ui.designsystem

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.SheetFrame
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A sheet that opens already visible slides up from the bottom; it once appeared in place with no motion. */
@RunWith(AndroidJUnit4::class)
class SheetSlidesInTest {
    @get:Rule
    val rule = createComposeRule()

    private fun sheetTop() = rule.onNode(SemanticsMatcher.expectValue(SemanticsProperties.PaneTitle, PANE))
        .fetchSemanticsNode().boundsInRoot.top

    @Test
    fun aSheetShownFromHiddenRunsItsEnterTransition() {
        rule.mainClock.autoAdvance = false
        rule.setContent {
            AppTheme(dark = false, reduceMotion = false) {
                Box(Modifier.size(400.dp, 600.dp)) {
                    SheetFrame(visible = true, onDismiss = {}, modifier = Modifier, paneTitle = PANE) {
                        AppText("Review")
                    }
                }
            }
        }
        rule.mainClock.advanceTimeByFrame()
        rule.mainClock.advanceTimeByFrame()
        val early = sheetTop()
        rule.mainClock.advanceTimeBy(SETTLE_MS)
        val settled = sheetTop()
        assertTrue("the sheet starts below where it settles: $early vs $settled", early > settled + 1f)
        rule.mainClock.advanceTimeBy(SETTLE_MS)
        assertEquals(settled, sheetTop(), 1f)
    }

    private companion object {
        const val PANE = "Sheet"
        const val SETTLE_MS = 2_000L
    }
}
