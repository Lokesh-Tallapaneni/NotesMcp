package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatKind
import app.notesmcp.android.domain.model.ChatMember

/** The chat's agents that can still get messages: not removed (deleted, or its key revoked). */
fun reachableMembers(chat: Chat): List<ChatMember> = chat.members.filter { it.state != AgentState.REMOVED }

/** The agents a new chat may include: each direct chat's agent, unless it was removed. As the web's New chat. */
fun newChatAgents(chats: List<Chat>): List<ChatMember> =
    chats.filter { it.kind == ChatKind.DIRECT }.mapNotNull { it.members.singleOrNull() }
        .filter { it.state != AgentState.REMOVED }
