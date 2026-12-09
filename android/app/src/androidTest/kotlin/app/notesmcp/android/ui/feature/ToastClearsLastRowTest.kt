package app.notesmcp.android.ui.feature

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.hasScrollAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performScrollToNode
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.domain.freshness.Freshness
import app.notesmcp.android.domain.model.NavCounts
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.ui.common.ResourceScreen
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.WindowSize
import app.notesmcp.android.ui.designsystem.components.LocalToastClearance
import app.notesmcp.android.ui.designsystem.components.ToastClearance
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.notes.notesContent
import app.notesmcp.android.ui.navigation.AppShell
import app.notesmcp.android.ui.navigation.Destination
import app.notesmcp.android.ui.navigation.ShellState
import java.time.LocalDate
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A toast never hides a row for good: with one showing, the list scrolls its last row above the toast. */
@RunWith(AndroidJUnit4::class)
class ToastClearsLastRowTest {
    @get:Rule
    val rule = createComposeRule()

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

    private var toast by mutableStateOf<ToastMessage?>(null)

    private fun showNotesWithAToastSlot() = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            CompositionLocalProvider(LocalToastClearance provides ToastClearance()) {
                AppShell(
                    state = ShellState(Destination.NOTES, NavCounts(0, 0, 0, 0, 0), ConnectionState.ONLINE, false),
                    onSelect = {},
                    onSignIn = {},
                    windowSize = WindowSize.COMPACT,
                    onQuickAdd = {}
                ) {
                    Box(Modifier.fillMaxSize()) {
                        ResourceScreen(
                            state = ResourceState.Content(
                                List(NOTES) { note(it) },
                                Freshness.JustNow,
                                refreshing = false,
                                refreshError = null
                            ),
                            title = "Notes",
                            onRefresh = {}
                        ) { notes -> notesContent(notes, LocalDate.of(2026, 11, 23), "", {}, {}) }
                        ToastHost(toast, {}, Modifier.align(Alignment.BottomCenter))
                    }
                }
            }
        }
    }

    // One semantics scroll, not a run of flings: flings settle on the test clock and can outlast the toast.
    private fun scrollToTheEnd() {
        rule.onNode(hasScrollAction()).performScrollToNode(hasText(LAST_NOTE))
        rule.waitForIdle()
    }

    @Test
    fun withAToastShowingTheLastRowScrollsAboveIt() {
        showNotesWithAToastSlot()
        toast = ToastMessage(1, "Added to Inbox: Buy milk", undo = {})
        rule.waitForIdle()
        scrollToTheEnd()
        val toastTop = rule.onNodeWithText("Added to Inbox: Buy milk").getUnclippedBoundsInRoot().top
        val lastRowBottom = rule.onNodeWithText(LAST_NOTE).getUnclippedBoundsInRoot().bottom
        assertTrue("the last row ends at $lastRowBottom, below the toast's top at $toastTop", lastRowBottom <= toastTop)
    }

    private companion object {
        const val NOTES = 60
        val LAST_NOTE = "Note ${(NOTES - 1).toString().padStart(2, '0')}"
    }
}
