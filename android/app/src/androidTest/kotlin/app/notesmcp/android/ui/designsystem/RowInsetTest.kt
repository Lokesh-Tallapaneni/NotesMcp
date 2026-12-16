package app.notesmcp.android.ui.designsystem

import androidx.compose.foundation.layout.Column
import androidx.compose.runtime.Composable
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.common.FieldRow
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.PageHeader
import app.notesmcp.android.ui.common.SheetTitle
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.Panel
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * A hint or a label-and-value row adds the page's side margin on a page, and none inside a dialog, a sheet or a card,
 * which already have theirs: there it lines up with the title above it instead of sitting 16 dp further in.
 */
@RunWith(AndroidJUnit4::class)
class RowInsetTest {
    @get:Rule
    val rule = createComposeRule()

    private fun show(content: @Composable () -> Unit) =
        rule.setContent { AppTheme(dark = false, reduceMotion = true) { content() } }

    private fun left(text: String) = rule.onNodeWithText(text).fetchSemanticsNode().boundsInRoot.left

    @Test
    fun inADialogTheHintLinesUpWithTheTitle() {
        show { AppDialog("Your name", {}) { MutedText("Shown on your tasks") } }
        assertEquals(left("Your name"), left("Shown on your tasks"), 1f)
    }

    @Test
    fun inASheetTheHintLinesUpWithTheTitle() {
        show {
            BottomSheet(visible = true, onDismiss = {}) {
                SheetTitle("Move to a project")
                MutedText("No projects yet")
                FieldRow("State", "Connected")
            }
        }
        assertEquals(left("Move to a project"), left("No projects yet"), 1f)
        assertEquals(left("Move to a project"), left("State"), 1f)
    }

    @Test
    fun inACardTheHintAndRowLineUpWithTheHeading() {
        show {
            Panel {
                AppText("Appearance")
                MutedText("Offline")
                FieldRow("Palette", "Graphite")
            }
        }
        assertEquals(left("Appearance"), left("Offline"), 1f)
        assertEquals(left("Appearance"), left("Palette"), 1f)
    }

    @Test
    fun aPageTitleWithoutBackStartsAtThePageMargin() {
        var margin = 0f
        show {
            margin = with(LocalDensity.current) { Spacing.lg.toPx() }
            Column {
                PageHeader("Upcoming")
                MutedText("Nothing due this week")
            }
        }
        assertEquals(margin, left("Upcoming"), 1f)
    }

    @Test
    fun onAPageTheHintKeepsThePageMargin() {
        var margin = 0f
        show {
            margin = with(LocalDensity.current) { Spacing.lg.toPx() }
            Column { MutedText("Nothing due this week") }
        }
        assertEquals(margin, left("Nothing due this week"), 1f)
    }
}
