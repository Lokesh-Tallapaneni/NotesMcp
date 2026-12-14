package app.notesmcp.android.domain.reminder

import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatList
import java.time.Duration
import java.time.Instant

/** A chat to tell the person about: an agent answered them, or messages wait for their approval. */
data class ChatNotice(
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

    fun plan(chats: ChatList, now: Instant, alreadyShown: Set<String>): List<ChatNotice> = (chats.recent + chats.older)
        .filter { !it.archived && (it.waiting > 0 || it.unread) }
        .mapNotNull { chat -> chat.lastActivityAt?.takeIf { it >= now.minus(WINDOW) }?.let { chat to it } }
        .map { (chat, at) -> notice(chat, at) }
        .filter { it.key !in alreadyShown }

    private fun notice(chat: Chat, at: Instant): ChatNotice {
        val kind = if (chat.waiting > 0) "held" else "answer"
        val key = "chat:${chat.id}:$kind@$at"
        return ChatNotice(key, chat.id, chat.title, chat.waiting, chat.previewAuthor, chat.preview)
    }
}
