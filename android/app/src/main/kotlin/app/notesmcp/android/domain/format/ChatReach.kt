package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatKind
import app.notesmcp.android.domain.model.ChatMember

/** The chat's agents that can still get messages: not removed (deleted, or its key revoked). */
fun reachableMembers(chat: Chat): List<ChatMember> = chat.members.filter { it.state != AgentState.REMOVED }

/**
 * The agents a new group may include: each direct conversation's agent once (an agent has many), unless it was
 * removed. As the web's New group.
 */
fun newChatAgents(chats: List<Chat>): List<ChatMember> =
    chats.filter { it.kind == ChatKind.DIRECT }.mapNotNull { it.members.singleOrNull() }
        .filter { it.state != AgentState.REMOVED }
        .distinctBy { it.prefix }
