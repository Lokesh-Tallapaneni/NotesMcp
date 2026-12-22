package app.notesmcp.android.ui.feature

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.domain.model.ItemDetail
import app.notesmcp.android.domain.model.NavCounts
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.ui.common.WindowSize
import app.notesmcp.android.ui.common.toRowContent
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.item.ItemActionBar
import app.notesmcp.android.ui.feature.item.ItemActionsUiState
import app.notesmcp.android.ui.feature.tasks.BatchBar
import app.notesmcp.android.ui.feature.tasks.BatchUiState
import app.notesmcp.android.ui.navigation.AppShell
import app.notesmcp.android.ui.navigation.Destination
import app.notesmcp.android.ui.navigation.ShellState
import org.junit.Assert.assertEquals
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

    /** Cut means an ellipsis on the last line or lines that do not fit the height; a whole word on one line is fine. */
    private fun overflows(text: String): Boolean =
        layoutOf(text).let { it.isLineEllipsized(it.lineCount - 1) || it.didOverflowHeight }

    private fun layoutOf(text: String): TextLayoutResult {
        val layouts = mutableListOf<TextLayoutResult>()
        rule.onNodeWithText(text, useUnmergedTree = true)
            .performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        return layouts.first()
    }

    private fun why(text: String): String = layoutOf(text).let {
        "$text was cut: lines=${it.lineCount} ellipsis=${it.isLineEllipsized(it.lineCount - 1)} " +
            "height overflow=${it.didOverflowHeight}"
    }

    @Test
    fun everyItemActionIsOnScreenAtDoubleFont() {
        val stamp = "2026-12-01T09:00:00Z"
        val task = ItemDetail(
            id = "item1", title = "Title", body = "", bodyTruncated = false, isTask = true, done = false,
            status = null, daysOverdue = 0, priority = null, dueAt = null, snoozedUntil = null, projectId = null,
            projectName = null, tags = emptyList(), source = "local", externalUrl = "", createdAt = stamp,
            updatedAt = stamp, archived = false, placeholder = false, lastChange = null, children = emptyList(),
            waitsOn = emptyList(), holdsUp = emptyList(), progress = null, links = emptyList(), backlinks = emptyList()
        )
        atDoubleFont {
            Box(Modifier.width(360.dp)) {
                ItemActionBar(task, ItemActionsUiState(canWrite = true), onEvent = {}, onOpenSheet = {})
            }
        }
        rule.onNodeWithText("More").assertIsDisplayed()
        rule.onNodeWithText("Snooze").assertIsDisplayed()
    }

    @Test
    fun anOpenTasksActionsFitOneLineAtTheDefaultFont() {
        val stamp = "2026-12-01T09:00:00Z"
        val task = ItemDetail(
            id = "item1", title = "Title", body = "", bodyTruncated = false, isTask = true, done = false,
            status = null, daysOverdue = 0, priority = null, dueAt = null, snoozedUntil = null, projectId = null,
            projectName = null, tags = emptyList(), source = "local", externalUrl = "", createdAt = stamp,
            updatedAt = stamp, archived = false, placeholder = false, lastChange = null, children = emptyList(),
            waitsOn = emptyList(), holdsUp = emptyList(), progress = null, links = emptyList(), backlinks = emptyList()
        )
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                Box(Modifier.width(360.dp)) {
                    ItemActionBar(task, ItemActionsUiState(canWrite = true), onEvent = {}, onOpenSheet = {})
                }
            }
        }
        // Five buttons wrapped and left More alone on a second line; Archive is now in More.
        rule.onNodeWithText("Archive").assertDoesNotExist()
        val top = rule.onNodeWithText("Complete").getUnclippedBoundsInRoot().top
        assertEquals(top, rule.onNodeWithText("More").getUnclippedBoundsInRoot().top)
    }

    @Test
    fun everyBatchActionIsOnScreenAtDoubleFont() {
        atDoubleFont {
            Box(Modifier.width(360.dp)) {
                BatchBar(BatchUiState(canWrite = true, selected = setOf("a", "b")), onEvent = {}, onOpenSheet = {})
            }
        }
        rule.onNodeWithText("2 selected").assertIsDisplayed()
        listOf("Clear selection", "Complete", "Set due date", "Move to project", "More actions").forEach {
            rule.onNodeWithContentDescription(it).assertIsDisplayed()
        }
    }

    @Test
    fun theOverdueTextIsShownWholeAtDoubleFont() {
        atDoubleFont { ListRow(overdue.toRowContent(), onClick = {}) }
        rule.onNodeWithText("189 days overdue").assertIsDisplayed()
        assertFalse(why("189 days overdue"), overflows("189 days overdue"))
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
            assertFalse(why(label), overflows(label))
            rule.onNodeWithText(label).getUnclippedBoundsInRoot()
        }
        bounds.zipWithNext().forEach { (left, right) -> assertTrue("labels overlap", left.right <= right.left) }
    }
}
