package app.notesmcp.android.ui.feature

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.domain.model.NavCounts
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.ui.common.WindowSize
import app.notesmcp.android.ui.common.toRowContent
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.navigation.AppShell
import app.notesmcp.android.ui.navigation.Destination
import app.notesmcp.android.ui.navigation.ShellState
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Spec 11.6 promises 200% text: rows keep their due text whole and the bottom bar keeps its labels apart. */
@RunWith(AndroidJUnit4::class)
class LargeFontTest {
    @get:Rule
    val rule = createComposeRule()

    private fun atDoubleFont(content: @Composable () -> Unit) = rule.setContent {
        val density = LocalDensity.current
        CompositionLocalProvider(LocalDensity provides Density(density.density, fontScale = 2f)) {
            AppTheme(dark = false, reduceMotion = true) { content() }
        }
    }

    private val overdue = TaskSummary(
        id = "a",
        title = "Write the payments migration runbook before the freeze starts",
        status = TaskStatus.OVERDUE,
        daysOverdue = 189,
        dueAt = null,
        done = false,
        projectName = "Payments revamp",
        source = "local",
        tags = listOf("backend", "ops", "risk"),
        priority = null,
        waitingOn = 0,
        holdsUp = 0,
        pending = false
    )

    private fun overflows(text: String): Boolean {
        val layouts = mutableListOf<TextLayoutResult>()
        rule.onNodeWithText(text).performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        return layouts.first().hasVisualOverflow
    }

    @Test
    fun theOverdueTextIsShownWholeAtDoubleFont() {
        atDoubleFont { ListRow(overdue.toRowContent(), onClick = {}) }
        rule.onNodeWithText("189 days overdue").assertIsDisplayed()
        assertFalse("overdue text was cut", overflows("189 days overdue"))
    }

    @Test
    fun theBottomBarKeepsEveryLabelWholeAndApartAtDoubleFont() {
        atDoubleFont {
            AppShell(
                state = ShellState(Destination.TODAY, NavCounts(3, 0, 0, 2, 0), ConnectionState.ONLINE, false),
                onSelect = {},
                onSignIn = {},
                windowSize = WindowSize.COMPACT,
                sideInsets = WindowInsets(0.dp, 0.dp, 0.dp, 0.dp)
            ) { Box { AppText("content") } }
        }
        rule.onNodeWithText("content").assertIsDisplayed()
        val labels = listOf("Today", "Inbox", "Tasks", "Notes", "Menu")
        val bounds = labels.map { label ->
            rule.onNodeWithText(label).assertIsDisplayed()
            assertFalse("$label was cut", overflows(label))
            rule.onNodeWithText(label).getUnclippedBoundsInRoot()
        }
        bounds.zipWithNext().forEach { (left, right) -> assertTrue("labels overlap", left.right <= right.left) }
    }
}
