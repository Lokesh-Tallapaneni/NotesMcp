package app.notesmcp.android.ui.feature.lists

import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatKind
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A conversation on its agent's page says it is unread in words, not only with a dot and bold text. */
@RunWith(AndroidJUnit4::class)
class ConversationRowUnreadTest {
    @get:Rule
    val rule = createComposeRule()

    private val chat = Chat(
        "c1", ChatKind.DIRECT, "Planner", ChatMode.AUTO, false, false, emptyList(),
        null, "Done: shipped", "Planner", 0
    )

    private fun spoken(unread: Boolean): String {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                ChatRow(chat.copy(unread = unread), modifier = Modifier.testTag("row"), title = "First conversation") {}
            }
        }
        return rule.onNodeWithTag("row").fetchSemanticsNode().config[SemanticsProperties.ContentDescription]
            .joinToString()
    }

    @Test
    fun anUnreadConversationSaysSo() {
        val said = spoken(unread = true)
        assertTrue(said, said.startsWith("First conversation. Unread."))
    }

    @Test
    fun aReadConversationDoesNotSayUnread() {
        val said = spoken(unread = false)
        assertFalse(said, "Unread" in said)
    }
}
