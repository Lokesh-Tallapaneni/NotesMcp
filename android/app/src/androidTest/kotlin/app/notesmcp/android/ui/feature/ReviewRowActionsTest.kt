package app.notesmcp.android.ui.feature

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.getOrNull
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipeLeft
import androidx.compose.ui.test.swipeRight
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.domain.model.ReviewContent
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.review.AlsoWaiting
import app.notesmcp.android.ui.feature.review.ReviewActionsEvent
import app.notesmcp.android.ui.feature.review.ReviewActionsUiState
import app.notesmcp.android.ui.feature.review.reviewSections
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Review on a phone: each change has Keep and Revert, a swipe right or left does the same, and Keep all is on top. */
@RunWith(AndroidJUnit4::class)
class ReviewRowActionsTest {
    @get:Rule
    val rule = createComposeRule()

    private val sent = mutableListOf<ReviewActionsEvent>()
    private val jumped = mutableListOf<AlsoWaiting.Place>()

    private fun change(id: Long, title: String, at: String) = ChangeEntry(
        id, "i$id", title, "local", "add_item", "planner agent", at, emptyList(),
        isAgent = true, review = null, refused = false, needed = null
    )

    private fun show(
        review: ReviewActionsUiState,
        changes: List<ChangeEntry> = listOf(change(7, "Pay rent", "2026-11-30T09:00:00Z")),
        elsewhere: AlsoWaiting = AlsoWaiting()
    ) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            Box(Modifier.width(360.dp)) {
                val content = ReviewContent(changes, changesWaiting = 308)
                LazyColumn {
                    reviewSections(
                        content,
                        onOpen = {},
                        review = review,
                        onReview = { sent += it },
                        elsewhere = elsewhere,
                        onJump = { jumped += it }
                    )
                }
            }
        }
    }

    @Test
    fun reviewHoldsOnlyChangesWithNoTabsOrHeadings() {
        show(ReviewActionsUiState(canWrite = true, ownLabel = "phone"))
        rule.onNodeWithText("Changes").assertDoesNotExist()
        rule.onNodeWithText("Keep 308 changes").assertExists()
        rule.onNodeWithText("Also waiting for you").assertDoesNotExist()
    }

    @Test
    fun whatWaitsElsewhereIsListedBelowAndOpensItsScreen() {
        show(
            ReviewActionsUiState(canWrite = true, ownLabel = "phone"),
            elsewhere = AlsoWaiting(agents = 2, sources = 1)
        )
        rule.onNodeWithText("Also waiting for you").assertExists()
        rule.onNodeWithText("1 source needs attention in Sources").assertExists()
        rule.onNodeWithText("2 agent messages or questions in Agents").performClick()
        assertEquals(listOf(AlsoWaiting.Place.AGENTS), jumped)
    }

    @Test
    fun aChangeIsKeptByItsButtonOrASwipeRight() {
        show(ReviewActionsUiState(canWrite = true, ownLabel = "phone"))
        rule.onNodeWithContentDescription("Keep: Pay rent").performClick()
        assertEquals(listOf(ReviewActionsEvent.Accept(7, "Pay rent")), sent)
        rule.onNodeWithText("Pay rent").performTouchInput { swipeRight() }
        assertEquals(List(2) { ReviewActionsEvent.Accept(7, "Pay rent") }, sent)
    }

    @Test
    fun aChangeIsRevertedByItsButtonOrASwipeLeft() {
        show(ReviewActionsUiState(canWrite = true, ownLabel = "phone"))
        rule.onNodeWithContentDescription("Revert: Pay rent").performClick()
        assertEquals(listOf(ReviewActionsEvent.Revert(7, "Pay rent")), sent)
        rule.onNodeWithText("Pay rent").performTouchInput { swipeLeft() }
        assertEquals(2, sent.size)
    }

    @Test
    fun talkBackCanUndoWithoutTheGesture() {
        show(ReviewActionsUiState(canWrite = true, ownLabel = "phone"))
        val undo = SemanticsMatcher("can be undone") { node ->
            node.config.getOrNull(SemanticsActions.CustomActions).orEmpty().any { it.label == "Revert" }
        }
        rule.onNode(undo).assertExists()
    }

    @Test
    fun keepAllIsOnTopAndARunHasNoButtonsOfItsOwn() {
        val run = listOf(change(9, "Buy milk", "2026-11-30T09:01:00Z"), change(8, "Call Sam", "2026-11-30T09:00:00Z"))
        show(ReviewActionsUiState(canWrite = true, ownLabel = "phone"), run)
        rule.onNodeWithText("Keep 308 changes").assertExists()
        rule.onNodeWithText("planner agent · 2 changes").assertDoesNotExist()
        rule.onNodeWithText("Keep 2").assertDoesNotExist()
        rule.onNodeWithText("Revert 2").assertDoesNotExist()
    }

    @Test
    fun aViewOnlyKeyIsNotOfferedKeepOrTheSwipe() {
        show(ReviewActionsUiState(canWrite = false))
        rule.onNodeWithText("Keep", substring = true).assertDoesNotExist()
        rule.onNodeWithText("Revert").assertDoesNotExist()
        rule.onNodeWithText("Pay rent").performTouchInput { swipeLeft() }
        assertEquals(emptyList<ReviewActionsEvent>(), sent)
    }
}
