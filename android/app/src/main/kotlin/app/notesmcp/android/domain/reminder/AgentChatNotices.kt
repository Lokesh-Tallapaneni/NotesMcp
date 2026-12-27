package app.notesmcp.android.domain.reminder

import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatAsking
import app.notesmcp.android.domain.model.ChatList
import java.time.Duration
import java.time.Instant

/** A chat to tell the person about: an agent answered them, or messages wait for their approval. */
data class ChatAlert(
    val key: String,
    val chatId: String,
    val title: String,
    /** Messages waiting for approval; 0 for an answer. */
    val waiting: Int,
    val author: String?,
    val preview: String?,
    /** The tool call waiting for your Allow or Deny, answered from the notification; [preview] is what it would do. */
    val askId: String? = null
) {
    val asking: Boolean get() = askId != null
}

/** The alert for a tool call waiting in a conversation, and since when. */
internal fun askAlert(chatId: String, title: String, asking: ChatAsking?): Pair<ChatAlert, Instant>? =
    asking?.let { ask ->
        ChatAlert("chat:$chatId:ask@${ask.at}", chatId, title, 0, ask.author, ask.label, askId = ask.id) to ask.at
    }

/** Chooses which agent chats to announce now. Pure: no clock, no storage. */
object AgentChatNotices {
    /** Only what happened since about the last check counts, so a first check does not announce old chats. */
    val WINDOW: Duration = Duration.ofMinutes(30)

    fun plan(chats: ChatList, now: Instant, alreadyShown: Set<String>): List<ChatAlert> = (chats.recent + chats.older)
        .filter { !it.archived }
        .mapNotNull { chat -> asked(chat) ?: if (chat.waiting > 0) held(chat) else answer(chat) }
        .filter { (alert, at) -> at >= now.minus(WINDOW) && alert.key !in alreadyShown }
        .map { it.first }

    /** An agent is starting or answering in a chat you can see, so an ask or an answer may come within minutes. */
    fun checkSoon(chats: ChatList): Boolean = (chats.recent + chats.older)
        .filter { !it.archived }
        .any { chat -> chat.members.any { it.state == AgentState.WORKING || it.state == AgentState.STARTING } }

    /** A tool call waiting for your answer, once per ask: it is refused unanswered after 30 minutes. */
    private fun asked(chat: Chat): Pair<ChatAlert, Instant>? = askAlert(chat.id, chat.title, chat.asking)

    /** Messages waiting for approval, as of the chat's latest activity. */
    private fun held(chat: Chat): Pair<ChatAlert, Instant>? = chat.lastActivityAt?.let { at ->
        ChatAlert("chat:${chat.id}:held@$at", chat.id, chat.title, chat.waiting, chat.previewAuthor, chat.preview) to at
    }

    /** The unread answer itself: a message you sent since does not make it new again or become its text. */
    private fun answer(
        chat: Chat
    ): Pair<ChatAlert, Instant>? = chat.unreadAnswer?.takeIf { chat.unread }?.let { answer ->
        ChatAlert("chat:${chat.id}:answer:${answer.id}", chat.id, chat.title, 0, answer.author, answer.preview) to
            answer.at
    }
}
