package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.longClick
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.unit.width
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class BoardMoveSheetTest {
    @get:Rule
    val rule = createComposeRule()

    private val moved = mutableListOf<Pair<String, String>>()

    private val lanes = listOf(
        BoardLane("new", "Fresh", 1, listOf(BoardCard("r1", "Acme"))),
        BoardLane("won", "Closed", 0, emptyList()),
        BoardLane("other", "Elsewhere", 1, listOf(BoardCard("r2", "Dune")), takesMoves = false)
    )

    // Both boards are an item of a screen's list, where a sheet drawn inside the board has no height to take.
    private fun show() = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            val moves = rememberBoardMoves()
            Box {
                LazyColumn { item { Board(lanes, moves, {}) { card, to -> moved += card.id to to } } }
                BoardMoveSheet(moves)
            }
        }
    }

    @Test
    fun aLongPressOnACardInAListAsksWhereToMoveItAndMovesIt() {
        show()
        rule.onNodeWithText("Acme").performTouchInput { longClick() }
        rule.onNodeWithText("Move to…").assertIsDisplayed()
        rule.onAllNodesWithText("Closed")[1].performClick()
        rule.waitForIdle()
        assertEquals(listOf("r1" to "won"), moved)
    }

    @Test
    fun aColumnNoCardCanMoveIntoIsNotOffered() {
        show()
        val before = rule.onAllNodesWithText("Elsewhere").fetchSemanticsNodes().size
        rule.onNodeWithText("Acme").performTouchInput { longClick() }
        rule.onAllNodesWithText("Closed").fetchSemanticsNodes().let { assertEquals(2, it.size) }
        assertEquals(before, rule.onAllNodesWithText("Elsewhere").fetchSemanticsNodes().size)
    }

    @Test
    fun anEmptyColumnIsOnlyItsHeader() {
        show()
        val full = rule.onNodeWithTag("lane:new").getUnclippedBoundsInRoot().width
        val empty = rule.onNodeWithTag("lane:won").getUnclippedBoundsInRoot().width
        assertTrue(empty < full / 2)
        rule.onAllNodesWithText("Nothing", substring = true).assertCountEquals(0)
    }
}
