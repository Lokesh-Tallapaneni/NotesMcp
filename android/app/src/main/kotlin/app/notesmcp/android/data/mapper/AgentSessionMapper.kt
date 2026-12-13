package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.dto.AgentChatDto
import app.notesmcp.android.data.remote.dto.AgentChatListDto
import app.notesmcp.android.data.remote.dto.AgentChatPostDto
import app.notesmcp.android.data.remote.dto.AgentChatStepDto
import app.notesmcp.android.data.remote.dto.AgentChatViewDto
import app.notesmcp.android.data.remote.dto.AgentSessionDto
import app.notesmcp.android.data.remote.dto.AgentSessionsDto
import app.notesmcp.android.domain.model.AgentPermission
import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatKind
import app.notesmcp.android.domain.model.ChatList
import app.notesmcp.android.domain.model.ChatMember
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.domain.model.ChatPost
import app.notesmcp.android.domain.model.ChatView
import app.notesmcp.android.domain.model.HeldReason
import app.notesmcp.android.domain.model.MessageStatus
import app.notesmcp.android.domain.model.PausedPair
import app.notesmcp.android.domain.model.Recipient
import app.notesmcp.android.domain.model.RunningAgent
import app.notesmcp.android.domain.model.RunningAgents
import app.notesmcp.android.domain.model.StepOutcome
import app.notesmcp.android.domain.model.TurnProgress
import app.notesmcp.android.domain.model.TurnStep
import java.time.Instant
import java.time.OffsetDateTime

fun AgentSessionsDto.toRunningAgents() = RunningAgents(items.map { it.toAgent() }, canManage, pairLimit)

fun AgentSessionDto.toAgent(): RunningAgent {
    val agentState = stateOf(state)
    return RunningAgent(
        id = id,
        name = name,
        runtimeLabel = runtimeLabel,
        state = agentState,
        stateText = stateText,
        lastError = lastError?.trim()?.ifBlank { null },
        permission = permissionOf(permissionMode),
        workingSince = workingSince?.takeIf { agentState == AgentState.WORKING }?.let(::instantOf),
        paused = paused.map { PausedPair(it.pair, name, it.peerName) }
    )
}

fun AgentChatListDto.toChatList() = ChatList(recent.map { it.toChat() }, older.map { it.toChat() })

fun AgentChatDto.toChat() = Chat(
    id = id,
    kind = when (kind) {
        "direct" -> ChatKind.DIRECT
        "pair" -> ChatKind.PAIR
        "group" -> ChatKind.GROUP
        else -> ChatKind.UNKNOWN
    },
    title = title,
    // Anything but auto asks first: a mode this app does not know never sends without you.
    mode = if (mode == "auto") ChatMode.AUTO else ChatMode.APPROVE,
    paused = paused,
    archived = archived,
    members = members.map { ChatMember(it.prefix, it.name, it.agentId, it.state?.let(::stateOf), it.stateText) },
    lastActivityAt = lastActivityAt?.let(::instantOf),
    preview = preview,
    previewAuthor = previewAuthor,
    waiting = waiting
)

fun AgentChatPostDto.toPost() = ChatPost(
    id = id,
    chatId = chatId,
    author = author,
    authorPrefix = authorPrefix,
    mine = mine,
    body = body,
    createdAt = instantOf(createdAt),
    replyTo = replyTo,
    mentions = mentions,
    mentionsAll = mentionsAll,
    held = when (held) {
        "approval" -> HeldReason.APPROVAL
        "declined" -> HeldReason.DECLINED
        else -> null
    },
    editedBy = editedBy,
    notice = notice,
    recipients = recipients.map { Recipient(it.messageId, it.prefix, it.name, messageStatusOf(it.status), it.reason) },
    steps = steps
)

fun AgentChatStepDto.toStep() = TurnStep(
    id = id,
    label = label,
    outcome = when (outcome) {
        "running" -> StepOutcome.RUNNING
        "done" -> StepOutcome.DONE
        "failed" -> StepOutcome.FAILED
        else -> StepOutcome.UNKNOWN
    }
)

fun AgentChatViewDto.toChatView() = ChatView(
    chat = chat.toChat(),
    posts = posts.map { it.toPost() },
    queued = queued.map { it.toPost() },
    held = held,
    progress = progress.map { p ->
        TurnProgress(p.agentId, p.turnId, p.chatId, p.text, p.thinking, p.steps.map { it.toStep() }, p.moreSteps)
    },
    nextCursor = nextCursor
)

/** The server's status words, one to one; [MessageStatus.SENDING] is this phone's own and never comes from it. */
fun messageStatusOf(value: String) = when (value) {
    "waiting_for_approval" -> MessageStatus.WAITING_FOR_APPROVAL
    "not_sent" -> MessageStatus.NOT_SENT
    "queued" -> MessageStatus.QUEUED
    "waiting" -> MessageStatus.WAITING
    "sent" -> MessageStatus.SENT
    "read" -> MessageStatus.READ
    "answered" -> MessageStatus.ANSWERED
    "failed" -> MessageStatus.FAILED
    else -> MessageStatus.UNKNOWN
}

private fun instantOf(iso: String): Instant = OffsetDateTime.parse(iso).toInstant()

private fun stateOf(value: String) = when (value) {
    "starting" -> AgentState.STARTING
    "idle" -> AgentState.IDLE
    "working" -> AgentState.WORKING
    "stopped" -> AgentState.STOPPED
    "failed" -> AgentState.FAILED
    else -> AgentState.UNKNOWN
}

private fun permissionOf(value: String) = when (value) {
    "read-only" -> AgentPermission.READ_ONLY
    "edit" -> AgentPermission.EDIT
    "full" -> AgentPermission.FULL
    else -> AgentPermission.UNKNOWN
}
