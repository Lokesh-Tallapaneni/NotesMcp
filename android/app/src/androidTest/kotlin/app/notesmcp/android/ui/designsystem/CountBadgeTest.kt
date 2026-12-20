package app.notesmcp.android.ui.designsystem

import androidx.activity.ComponentActivity
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.unit.Density
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.CountBadge
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A count badge grows with large system text instead of cutting its digits off. */
@RunWith(AndroidJUnit4::class)
class CountBadgeTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    @Test
    fun atDoubleTextSizeTheBadgeIsAsTallAsItsDigits() {
        rule.setContent {
            val density = LocalDensity.current
            CompositionLocalProvider(LocalDensity provides Density(density.density, fontScale = 2f)) {
                AppTheme(dark = false, reduceMotion = true) { CountBadge(11) }
            }
        }
        val node = rule.onNodeWithText("11", useUnmergedTree = true)
        val layouts = mutableListOf<TextLayoutResult>()
        node.fetchSemanticsNode().config[SemanticsActions.GetTextLayoutResult].action?.invoke(layouts)
        val textHeight = layouts.single().multiParagraph.height
        val badgeHeight = node.fetchSemanticsNode().size.height
        assertTrue("badge $badgeHeight px is shorter than its text $textHeight px", badgeHeight >= textHeight - 1)
    }
}
