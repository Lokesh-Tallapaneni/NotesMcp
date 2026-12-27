package app.notesmcp.android.ui.feature.lists

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatKind
import app.notesmcp.android.domain.model.ChatMember
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.domain.model.ChatView
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** The header holds only Back, the name and ⋯; the mode is a chip on the members line, and Send is an icon. */
@RunWith(AndroidJUnit4::class)
class AgentChatHeaderTest {
    @get:Rule
    val rule = createComposeRule()

    private val at = Instant.parse("2026-12-13T10:00:00Z")
    private val builder = ChatMember("Bd4Qx9Lm", "Builder", "a1", AgentState.IDLE, "Running")
    private val reviewer = ChatMember("Rv8Kd2Pq", "Reviewer", "a2", AgentState.IDLE, "Running")
    private val group = Chat(
        "group:g1", ChatKind.GROUP, "Builder and Reviewer", ChatMode.APPROVE, paused = false, archived = false,
        members = listOf(builder, reviewer), lastActivityAt = at, preview = null, previewAuthor = null, waiting = 0
    )

    private fun show(state: AgentChatState, events: MutableList<ChatEvent> = mutableListOf()) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            AgentChatScreen(state, { events += it }, AgentActions(allowed = true, onCatalog = {}), {}, noRunLinks)
        }
    }

    private val view = ChatView(group, emptyList(), emptyList(), emptyList(), emptyList(), null)

    @Test
    fun theModeIsAChipBeforeTheMembersAndOpensTheSameChoice() {
        show(AgentChatState(view = view))
        val title = rule.onNodeWithText("Builder and Reviewer").fetchSemanticsNode().boundsInRoot
        val chip = rule.onNodeWithText("Approve each", substring = true)
        val chipBox = chip.fetchSemanticsNode().boundsInRoot
        assertTrue("the chip sits under the title, not beside it", chipBox.top >= title.bottom)
        chip.performClick()
        rule.onNodeWithText("Auto").assertIsDisplayed()
    }

    @Test
    fun sendIsARoundIconButton() {
        val events = mutableListOf<ChatEvent>()
        show(AgentChatState(view = view, draft = "Ship it"), events)
        rule.onNodeWithText("Send").assertDoesNotExist()
        rule.onNodeWithContentDescription("Send").assertIsEnabled().performClick()
        assertEquals(ChatEvent.Send, events.last())
    }
}
