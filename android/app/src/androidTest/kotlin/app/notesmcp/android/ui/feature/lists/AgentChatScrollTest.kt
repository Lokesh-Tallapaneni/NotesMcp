package app.notesmcp.android.ui.feature.lists

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipeDown
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatKind
import app.notesmcp.android.domain.model.ChatMember
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.domain.model.ChatPost
import app.notesmcp.android.domain.model.ChatView
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import java.time.Instant
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class AgentChatScrollTest {
    @get:Rule
    val rule = createComposeRule()

    private val at = Instant.parse("2026-12-13T10:00:00Z")
    private val planner = ChatMember("Kp3Lr7Qa", "Planner", "a1", AgentState.IDLE, "Running")
    private val chat = Chat(
        "direct:Kp3Lr7Qa", ChatKind.DIRECT, "Planner", ChatMode.APPROVE, paused = false, archived = false,
        members = listOf(planner), lastActivityAt = at, preview = null, previewAuthor = null, waiting = 0
    )

    private fun answer(id: String, body: String) = ChatPost(
        id, chat.id, "Planner", planner.prefix, false, body, at, replyTo = null, mentions = emptyList(),
        mentionsAll = false, held = null, editedBy = null, notice = false, recipients = emptyList(), steps = 0
    )

    private fun state(posts: List<ChatPost>, answers: Map<String, LiveAnswer> = emptyMap()) =
        AgentChatState(view = ChatView(chat, posts, emptyList(), emptyList(), emptyList(), null), answers = answers)

    @Test
    fun stopThisAnswerStaysOnScreenWhileALongAnswerGrows() {
        val text = (1..200).joinToString("\n") { "Line $it of a long answer." }
        val answer = LiveAnswer("a1", "t1", text, "", emptyList(), 0, at, part = 1)
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                val actions = AgentActions(allowed = true, onCatalog = {})
                AgentChatScreen(state(emptyList(), mapOf("a1" to answer)), {}, actions, {}, noRunLinks)
            }
        }
        rule.waitForIdle()
        rule.onNodeWithText("Line 200 of a long answer.", substring = true).assertIsDisplayed()
        rule.onNodeWithText("Stop this answer").assertIsDisplayed()
    }

    @Test
    fun theNewMessagesPillGoesToTheEndOfALongAnswerAndThenGoesAway() {
        val short = (1..30).map { answer("p$it", "Short answer number $it") }
        val long = answer("long", "A long answer begins. " + "Every word here keeps going. ".repeat(160) + "The end.")
        var current by mutableStateOf(state(short))
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                AgentChatScreen(current, {}, AgentActions(allowed = false, onCatalog = {}), {}, noRunLinks)
            }
        }
        rule.onRoot().performTouchInput { swipeDown(startY = height * 0.3f, endY = height * 0.7f) }
        rule.waitForIdle()
        current = state(short + long)
        rule.waitForIdle()
        rule.onNodeWithText("1 new message").performSemanticsAction(SemanticsActions.OnClick)
        rule.waitForIdle()

        rule.onNodeWithText("1 new message").assertDoesNotExist()
        val end = rule.onNodeWithText("The end.", substring = true).getUnclippedBoundsInRoot().bottom
        val composer = rule.onNodeWithText("Message Planner", useUnmergedTree = true).getUnclippedBoundsInRoot().top
        assertTrue("the end of the answer ($end) is above the composer ($composer)", end <= composer)
    }
}
