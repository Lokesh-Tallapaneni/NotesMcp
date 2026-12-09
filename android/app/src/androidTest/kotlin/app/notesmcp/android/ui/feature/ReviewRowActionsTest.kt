package app.notesmcp.android.ui.feature

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.domain.model.InboxContent
import app.notesmcp.android.domain.model.InboxTab
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.inbox.InboxActionsEvent
import app.notesmcp.android.ui.feature.inbox.InboxActionsUiState
import app.notesmcp.android.ui.feature.inbox.inboxSections
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Each agent change in Review can be kept or undone on its own, as on the web; Keep all is not the only way. */
@RunWith(AndroidJUnit4::class)
class ReviewRowActionsTest {
    @get:Rule
    val rule = createComposeRule()

    private val sent = mutableListOf<InboxActionsEvent>()

    private fun change(id: Long, title: String, at: String) = ChangeEntry(
        id, "i$id", title, "local", "add_item", "planner agent", at, emptyList(),
        isAgent = true, review = null, refused = false, needed = null
    )

    private fun show(
        review: InboxActionsUiState,
        changes: List<ChangeEntry> = listOf(change(7, "Pay rent", "2026-11-30T09:00:00Z"))
    ) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            Box(Modifier.width(360.dp)) {
                val content = InboxContent(changes, emptyList(), emptyList(), changesWaiting = 308)
                LazyColumn {
                    inboxSections(content, InboxTab.CHANGES, onOpen = {}, review = review, onReview = { sent += it })
                }
            }
        }
    }

    @Test
    fun aChangeIsKeptOrUndoneByItself() {
        show(InboxActionsUiState(canWrite = true, ownLabel = "phone"))
        rule.onNodeWithText("Keep").performClick()
        rule.onNodeWithText("Undo").performClick()
        assertEquals(listOf(InboxActionsEvent.Accept(7, "Pay rent"), InboxActionsEvent.Revert(7, "Pay rent")), sent)
    }

    @Test
    fun keepAllSaysHowManyChangesItKeeps() {
        show(InboxActionsUiState(canWrite = true, ownLabel = "phone"))
        rule.onNodeWithText("Keep 308 changes").assertExists()
    }

    @Test
    fun aRunOfOneAgentsChangesIsKeptOrUndoneAtOnce() {
        val run = listOf(change(9, "Buy milk", "2026-11-30T09:01:00Z"), change(8, "Call Sam", "2026-11-30T09:00:00Z"))
        show(InboxActionsUiState(canWrite = true, ownLabel = "phone"), run)
        rule.onNodeWithText("planner agent · 2 changes").assertExists()
        rule.onNodeWithText("Undo 2").performClick()
        assertEquals(listOf(InboxActionsEvent.ReviewRun(listOf(9L, 8L), keep = false)), sent)
    }

    @Test
    fun aViewOnlyKeyIsNotOfferedKeep() {
        show(InboxActionsUiState(canWrite = false))
        rule.onNodeWithText("Keep").assertDoesNotExist()
        rule.onNodeWithText("Undo").assertDoesNotExist()
    }
}
