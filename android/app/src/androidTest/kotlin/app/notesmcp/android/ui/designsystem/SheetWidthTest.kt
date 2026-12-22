package app.notesmcp.android.ui.designsystem

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.SheetFrame
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A sheet spans a phone's width; on a wide window (a phone on its side, a tablet) it is 640 dp, centred, as on the web. */
@RunWith(AndroidJUnit4::class)
class SheetWidthTest {
    @get:Rule
    val rule = createComposeRule()

    private fun showIn(width: Dp) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            Box(Modifier.size(width, 600.dp)) {
                SheetFrame(visible = true, onDismiss = {}, modifier = Modifier, paneTitle = PANE) { AppText("Review") }
            }
        }
    }

    private fun sheet() = rule.onNode(SemanticsMatcher.expectValue(SemanticsProperties.PaneTitle, PANE))
        .fetchSemanticsNode().boundsInRoot

    @Test
    fun onAWideWindowTheSheetIs640DpAndCentred() {
        showIn(900.dp)
        with(rule.density) {
            assertEquals(640.dp.toPx(), sheet().width, 1f)
            assertEquals(130.dp.toPx(), sheet().left, 1f)
        }
    }

    @Test
    fun onAPhoneTheSheetSpansTheWidth() {
        showIn(400.dp)
        with(rule.density) { assertEquals(400.dp.toPx(), sheet().width, 1f) }
    }

    private companion object {
        const val PANE = "Menu"
    }
}
