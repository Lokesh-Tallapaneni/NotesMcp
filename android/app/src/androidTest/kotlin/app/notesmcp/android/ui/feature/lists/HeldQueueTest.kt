package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.StateRestorationTester
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.HeldMessage
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** The Waiting for you queue: nothing is dropped while another action is on its way, and Don't send survives a turn. */
@RunWith(AndroidJUnit4::class)
class HeldQueueTest {
    @get:Rule
    val rule = createComposeRule()

    private val held = listOf(
        HeldMessage("m1", "direct:a", "Planner", "Planner", "Reviewer", "Ready?"),
        HeldMessage("m2", "direct:b", "Builder", "Builder", "Reviewer", "Shipped?")
    )

    private fun actions(enabled: Boolean, decline: (HeldMessage) -> Unit = {}) =
        HeldActions(onSend = {}, onDecline = decline, onOpen = {}, enabled = enabled)

    @Test
    fun whileAnotherActionIsOnItsWayNoSendCanBeTapped() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { LazyColumn { heldQueue(held, actions(enabled = false)) } }
        }
        rule.onNodeWithText("Send all 2", substring = true).assertIsNotEnabled()
        rule.onAllNodesWithText("Send").onFirst().assertIsNotEnabled()
    }

    @Test
    fun theDeclineConfirmWaitsForTheActionBeforeIt() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { DeclineDialog("Planner", "Reviewer", false, {}) {} }
        }
        rule.onAllNodesWithText("Don't send").onFirst().assertIsNotEnabled()
    }

    @Test
    fun anOpenDontSendAndItsReasonSurviveARotation() {
        val restore = StateRestorationTester(rule)
        restore.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                val target = rememberDeclineTarget(held)
                LazyColumn { heldQueue(held, actions(enabled = true, decline = target::open)) }
                target.message?.let { DeclineDialog(it.author, it.to, true, target::close) {} }
            }
        }
        rule.onAllNodesWithText("Don't send").onFirst().performClick()
        rule.onNode(hasSetTextAction()).performTextInput("Wait for the tests")
        restore.emulateSavedInstanceStateRestore()
        rule.onNode(hasSetTextAction() and hasText("Wait for the tests")).assertIsDisplayed()
        rule.onNodeWithText("Don't send Planner's message to Reviewer?").assertIsDisplayed()
        rule.onAllNodesWithText("Don't send").onFirst().assertIsEnabled()
    }
}
