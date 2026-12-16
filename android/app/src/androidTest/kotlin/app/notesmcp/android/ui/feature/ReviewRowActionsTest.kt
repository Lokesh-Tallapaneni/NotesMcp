package app.notesmcp.android.ui.feature

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.getOrNull
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipeLeft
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

/** Review by exception on a phone: Keep all is the one Keep, and a change is undone by swiping its row left. */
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
        changes: List<ChangeEntry> = listOf(change(7, "Pay rent", "2026-11-30T09:00:00Z")),
        tab: InboxTab = InboxTab.CHANGES
    ) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            Box(Modifier.width(360.dp)) {
                val content = InboxContent(changes, emptyList(), emptyList(), changesWaiting = 308)
                LazyColumn {
                    inboxSections(content, tab, onOpen = {}, review = review, onReview = { sent += it })
                }
            }
        }
    }

    @Test
    fun theChangesTabDoesNotRepeatItsNameAsAHeading() {
        show(InboxActionsUiState(canWrite = true, ownLabel = "phone"))
        rule.onNodeWithText("Changes").assertDoesNotExist()
        rule.onNodeWithText("Keep 308 changes").assertExists()
    }

    @Test
    fun allKeepsAHeadingPerKind() {
        show(InboxActionsUiState(canWrite = true, ownLabel = "phone"), tab = InboxTab.ALL)
        rule.onNodeWithText("Changes").assertExists()
    }

    @Test
    fun aChangeIsUndoneBySwipingItLeftAndKeepsItsWholeWidth() {
        show(InboxActionsUiState(canWrite = true, ownLabel = "phone"))
        rule.onNodeWithText("Keep").assertDoesNotExist()
        rule.onNodeWithText("Undo").assertDoesNotExist()
        rule.onNodeWithText("Pay rent").performTouchInput { swipeLeft() }
        assertEquals(listOf(InboxActionsEvent.Revert(7, "Pay rent")), sent)
    }

    @Test
    fun talkBackCanUndoWithoutTheGesture() {
        show(InboxActionsUiState(canWrite = true, ownLabel = "phone"))
        val undo = SemanticsMatcher("can be undone") { node ->
            node.config.getOrNull(SemanticsActions.CustomActions).orEmpty().any { it.label == "Undo" }
        }
        rule.onNode(undo).assertExists()
    }

    @Test
    fun keepAllIsTheOnlyKeepAndARunHasNoButtonsOfItsOwn() {
        val run = listOf(change(9, "Buy milk", "2026-11-30T09:01:00Z"), change(8, "Call Sam", "2026-11-30T09:00:00Z"))
        show(InboxActionsUiState(canWrite = true, ownLabel = "phone"), run)
        rule.onNodeWithText("Keep 308 changes").assertExists()
        rule.onNodeWithText("planner agent · 2 changes").assertDoesNotExist()
        rule.onNodeWithText("Keep 2").assertDoesNotExist()
        rule.onNodeWithText("Undo 2").assertDoesNotExist()
    }

    @Test
    fun aViewOnlyKeyIsNotOfferedKeepOrTheSwipe() {
        show(InboxActionsUiState(canWrite = false))
        rule.onNodeWithText("Keep", substring = true).assertDoesNotExist()
        rule.onNodeWithText("Pay rent").performTouchInput { swipeLeft() }
        assertEquals(emptyList<InboxActionsEvent>(), sent)
    }
}
