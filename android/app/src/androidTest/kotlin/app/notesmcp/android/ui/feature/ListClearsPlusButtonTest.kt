package app.notesmcp.android.ui.feature

import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.hasScrollAction
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipeUp
import androidx.compose.ui.unit.Dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.domain.freshness.Freshness
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.domain.model.NavCounts
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.ReviewContent
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.ui.common.ResourceScreen
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.WindowSize
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.notes.notesContent
import app.notesmcp.android.ui.feature.review.AlsoWaiting
import app.notesmcp.android.ui.feature.review.ReviewActionsUiState
import app.notesmcp.android.ui.feature.review.reviewSections
import app.notesmcp.android.ui.navigation.AppShell
import app.notesmcp.android.ui.navigation.Destination
import app.notesmcp.android.ui.navigation.ShellState
import java.time.LocalDate
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** The floating + never covers the end of a list: scrolled to the bottom, the last text sits above it. */
@RunWith(AndroidJUnit4::class)
class ListClearsPlusButtonTest {
    @get:Rule
    val rule = createComposeRule()

    private val today = LocalDate.of(2026, 11, 23)

    private fun note(n: Int) = NoteSummary(
        id = "n$n",
        title = "Note ${n.toString().padStart(2, '0')}",
        preview = "A line of preview text that belongs to note $n",
        updatedAt = "2026-11-23T10:%02d:00+00:00".format(59 - n),
        source = "local",
        isTask = false,
        done = false,
        archived = false
    )

    private fun task(n: Int) = TaskSummary(
        id = "t$n",
        title = "Task ${n.toString().padStart(2, '0')}",
        status = TaskStatus.OVERDUE,
        daysOverdue = 3,
        dueAt = null,
        done = false,
        projectName = null,
        source = "local",
        tags = emptyList(),
        priority = null,
        waitingOn = 0,
        holdsUp = 0,
        pending = false
    )

    private fun <D> showWithPlusButton(destination: Destination, value: D, content: LazyListScope.(D) -> Unit) =
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                AppShell(
                    state = ShellState(destination, NavCounts(0, 0, 0, 0, 0), ConnectionState.ONLINE, false),
                    onSelect = {},
                    onSignIn = {},
                    windowSize = WindowSize.COMPACT,
                    onQuickAdd = {}
                ) {
                    ResourceScreen(
                        state = ResourceState.Content(
                            value,
                            Freshness.JustNow,
                            refreshing = false,
                            refreshError = null
                        ),
                        title = "List",
                        onRefresh = {},
                        content = content
                    )
                }
            }
        }

    private fun scrollToTheEnd() {
        rule.onNode(hasScrollAction()).performTouchInput { repeat(SWIPES) { swipeUp() } }
        rule.waitForIdle()
    }

    private fun assertAbovePlus(text: String) {
        val plusTop: Dp = rule.onNodeWithContentDescription("New item").getUnclippedBoundsInRoot().top
        val bottom: Dp = rule.onNodeWithText(text, substring = true).getUnclippedBoundsInRoot().bottom
        assertTrue("'$text' ends at $bottom, below the top of the + button at $plusTop", bottom <= plusTop)
    }

    @Test
    fun theLastNoteAndTheFooterEndAboveThePlusButton() {
        showWithPlusButton(Destination.NOTES, List(NOTES) { note(it) }) { notes ->
            notesContent(notes, today, "", {}, {})
        }
        scrollToTheEnd()
        assertAbovePlus("Note ${(NOTES - 1).toString().padStart(2, '0')}")
        assertAbovePlus("Updated")
    }

    @Test
    fun theLastInboxRowAndTheFooterEndAboveThePlusButton() {
        val changes = List(NOTES) {
            ChangeEntry(
                it.toLong(), "i$it", "Change ${it.toString().padStart(2, '0')}", "local", "update_item", "Agent",
                "2026-11-30T09:00:00Z", emptyList(), isAgent = true, review = null, refused = false, needed = null
            )
        }
        showWithPlusButton(Destination.INBOX, ReviewContent(changes)) { content ->
            reviewSections(content, {}, ReviewActionsUiState(canWrite = true), {}, elsewhere = AlsoWaiting(agents = 1))
        }
        scrollToTheEnd()
        assertAbovePlus("1 agent message or question in Agents")
        assertAbovePlus("Updated")
    }

    private companion object {
        const val NOTES = 60
        const val SWIPES = 14
    }
}
