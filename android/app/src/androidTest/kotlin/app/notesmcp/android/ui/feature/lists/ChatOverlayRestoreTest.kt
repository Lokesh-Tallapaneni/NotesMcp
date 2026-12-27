package app.notesmcp.android.ui.feature.lists

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.StateRestorationTester
import androidx.compose.ui.test.junit4.createComposeRule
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
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A sheet open over the chat stays open when the phone turns (the activity is recreated). */
@RunWith(AndroidJUnit4::class)
class ChatOverlayRestoreTest {
    @get:Rule
    val rule = createComposeRule()

    private val at = Instant.parse("2026-12-13T10:00:00Z")
    private val builder = ChatMember("Bd4Qx9Lm", "Builder", "a1", AgentState.IDLE, "Running")
    private val reviewer = ChatMember("Rv8Kd2Pq", "Reviewer", "a2", AgentState.IDLE, "Running")
    private val group = Chat(
        "group:g1", ChatKind.GROUP, "Builder and Reviewer", ChatMode.APPROVE, paused = false, archived = false,
        members = listOf(builder, reviewer), lastActivityAt = at, preview = null, previewAuthor = null, waiting = 0
    )
    private val view = ChatView(group, emptyList(), emptyList(), emptyList(), emptyList(), null)

    @Test
    fun theModeSheetSurvivesRecreation() {
        val restore = StateRestorationTester(rule)
        restore.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                AgentChatScreen(AgentChatState(view = view), {
                }, AgentActions(allowed = true, onCatalog = {}), {}, noRunLinks)
            }
        }
        rule.onNodeWithText("Approve each", substring = true).performClick()
        rule.onNodeWithText("Auto").assertIsDisplayed()
        restore.emulateSavedInstanceStateRestore()
        rule.onNodeWithText("Auto").assertIsDisplayed()
    }
}
