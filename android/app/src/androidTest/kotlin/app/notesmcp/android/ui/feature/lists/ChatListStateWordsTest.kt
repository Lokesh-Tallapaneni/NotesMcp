package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatKind
import app.notesmcp.android.domain.model.ChatList
import app.notesmcp.android.domain.model.ChatMember
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Each agent's state is a word beside its name, group chats too, and a row is one spoken sentence. */
@RunWith(AndroidJUnit4::class)
class ChatListStateWordsTest {
    @get:Rule
    val rule = createComposeRule()

    private val planner = ChatMember("pl", "Planner", "a1", AgentState.WORKING, "Answering a message")
    private val coder = ChatMember("co", "Coder", "a2", AgentState.STOPPED, "Stopped")
    private val launch = Chat(
        "c1", ChatKind.GROUP, "launch", ChatMode.APPROVE, false, false, listOf(planner, coder),
        null, "Done: shipped", "Planner", 2
    )
    private val actions = ChatListActions({ opened += it }, {}, {}, {})
    private val opened = mutableListOf<String>()

    private val directory = DirectoryContent(
        DirectoryTab.AGENTS,
        ResourceState.Loading,
        ResourceState.Loading,
        ResourceState.Loading,
        null,
        DirectoryActions({}, {}, {}, {}, {}, noRunActions, {})
    )

    /** A group chat's row, as the directory lists the chats that are neither an agent's nor a group's. */
    private fun showRow() = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) { ChatRow(launch) { opened += launch.id } }
    }

    private fun show(state: ResourceState<ChatList>) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            LazyColumn { chatList(state, ChatFolds(), actions, directory) }
        }
    }

    @Test
    fun aGroupChatNamesEachAgentWithItsStateInWords() {
        showRow()
        rule.onNodeWithText("Planner · Answering a message").assertIsDisplayed()
        rule.onNodeWithText("Coder · Stopped").assertIsDisplayed()
    }

    @Test
    fun aRowIsOneSentenceWithTheStateAndWhatWaits() {
        showRow()
        val row = rule.onNodeWithContentDescription("launch", substring = true)
        row.assertIsDisplayed()
        val said = row.fetchSemanticsNode().config[androidx.compose.ui.semantics.SemanticsProperties.ContentDescription]
        val sentence = said.joinToString()
        assertEquals(true, "Planner · Answering a message" in sentence && "Coder · Stopped" in sentence)
        assertEquals(true, "2 to approve" in sentence)
        row.performClick()
        assertEquals(listOf("c1"), opened)
    }

    @Test
    fun whileTheListLoadsPlaceholderRowsShow() {
        show(ResourceState.Loading)
        rule.onNodeWithContentDescription("Loading").assertIsDisplayed()
    }
}
