package app.notesmcp.android.domain.reminder

import app.notesmcp.android.domain.model.Chat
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
    val preview: String?
)

/** Chooses which agent chats to announce now. Pure: no clock, no storage. */
object AgentChatNotices {
    /** Only what happened since about the last check counts, so a first check does not announce old chats. */
    val WINDOW: Duration = Duration.ofMinutes(30)

    fun plan(chats: ChatList, now: Instant, alreadyShown: Set<String>): List<ChatAlert> = (chats.recent + chats.older)
        .filter { !it.archived }
        .mapNotNull { chat -> if (chat.waiting > 0) held(chat) else answer(chat) }
        .filter { (alert, at) -> at >= now.minus(WINDOW) && alert.key !in alreadyShown }
        .map { it.first }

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
