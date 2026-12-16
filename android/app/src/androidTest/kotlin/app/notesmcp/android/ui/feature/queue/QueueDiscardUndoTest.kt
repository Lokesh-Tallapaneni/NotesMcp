package app.notesmcp.android.ui.feature.queue

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.outbox.ActionKind
import app.notesmcp.android.domain.outbox.ActionState
import app.notesmcp.android.domain.outbox.OutboxAction
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Discard names what went and offers Undo, so one slip does not lose an item that exists only on this phone. */
@RunWith(AndroidJUnit4::class)
class QueueDiscardUndoTest {
    @get:Rule
    val rule = createComposeRule()

    private val milk = OutboxAction(4, ActionKind.ITEM, "Buy milk", "local:4", ActionState.PENDING, null, 0, false)

    @Test
    fun discardedNamesTheItemAndUndoAsksForItBack() {
        val events = mutableListOf<QueueEvent>()
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                QueueScreen(QueueUiState(emptyList(), discarded = Discarded(4, "Buy milk")), { events += it }, {})
            }
        }
        rule.onNodeWithText("Discarded: Buy milk").assertIsDisplayed()
        rule.onNodeWithText("Undo").performClick()
        assertEquals(QueueEvent.UndoDiscard(4), events.first())
    }

    @Test
    fun discardAsksTheViewModelToHoldItNotDropIt() {
        val events = mutableListOf<QueueEvent>()
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                QueueScreen(QueueUiState(listOf(milk)), { events += it }, {})
            }
        }
        rule.onNodeWithText("Discard").performClick()
        assertEquals(listOf<QueueEvent>(QueueEvent.Discard(4)), events)
    }
}
