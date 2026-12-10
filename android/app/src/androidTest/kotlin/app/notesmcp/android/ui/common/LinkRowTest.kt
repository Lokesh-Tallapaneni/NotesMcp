package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.width
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class LinkRowTest {
    @get:Rule
    val rule = createComposeRule()

    private val title = "Write the payments migration runbook before the freeze starts on Friday morning"

    @Test
    fun aLinkRowSaysItsTypeAboveATitleThatMayTakeTwoLines() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                ListRow(
                    RowContent(title, ItemStatus.OPEN, kicker = "references", titleLines = 2),
                    {},
                    Modifier.width(260.dp)
                )
            }
        }
        val type = rule.onNodeWithText("references", useUnmergedTree = true).getUnclippedBoundsInRoot()
        val name = rule.onNodeWithText(title, useUnmergedTree = true)
        assertTrue(type.bottom <= name.getUnclippedBoundsInRoot().top)
        val layouts = mutableListOf<TextLayoutResult>()
        name.fetchSemanticsNode().config[SemanticsActions.GetTextLayoutResult].action?.invoke(layouts)
        assertEquals(2, layouts.single().lineCount)
    }
}
