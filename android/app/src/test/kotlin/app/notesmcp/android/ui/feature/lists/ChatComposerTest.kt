package app.notesmcp.android.ui.feature.lists

import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.ChatMember
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ChatComposerTest {
    private val planner = ChatMember("Kp3Lr7Qa", "Planner", "a1", AgentState.WORKING, "Answering a message")
    private val builder = ChatMember("Bd9Xy2Wq", "Builder", "a2", AgentState.IDLE, "Ready")

    @Test
    fun `mention_suggestions_list_chat_agents`() {
        assertEquals(
            listOf(MentionSuggestion("Planner", planner), MentionSuggestion("Builder", builder), MentionSuggestion.ALL),
            mentionSuggestions(listOf(planner, builder), "Hi @")
        )
        assertEquals(listOf(MentionSuggestion("Builder", builder)), mentionSuggestions(listOf(planner, builder), "@bu"))
    }

    @Test
    fun `a direct chat has no @all and words without an @ suggest nothing`() {
        assertEquals(listOf(MentionSuggestion("Planner", planner)), mentionSuggestions(listOf(planner), "@"))
        assertEquals(emptyList<MentionSuggestion>(), mentionSuggestions(listOf(planner, builder), "Hi there"))
        assertEquals(emptyList<MentionSuggestion>(), mentionSuggestions(listOf(planner, builder), "mail me@pl"))
        assertEquals(emptyList<MentionSuggestion>(), mentionSuggestions(listOf(planner, builder), "@Planner done"))
    }

    @Test
    fun `picking a suggestion replaces the word being typed`() {
        assertEquals("Hi @Planner ", completeMention("Hi @pl", "Planner"))
        assertEquals("@all ", completeMention("@", "all"))
        assertNull(mentionQuery("no tag here"))
    }

    @Test
    fun `the title being typed after open brackets is the link query`() {
        assertEquals("Rel", linkQuery("Follow [[Rel"))
        assertEquals("", linkQuery("[["))
        assertNull(linkQuery("Follow [[Release plan]] now"))
        assertNull(linkQuery("[[two\nlines"))
        assertNull(linkQuery("no brackets"))
    }

    @Test
    fun `picking a note closes its brackets`() {
        assertEquals("Follow [[Release plan]] ", completeLink("Follow [[Rel", "Release plan"))
    }
}
