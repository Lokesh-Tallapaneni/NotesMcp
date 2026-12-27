package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.dto.AgentChatAskDto
import app.notesmcp.android.data.remote.dto.AgentChatAskingDto
import app.notesmcp.android.data.remote.dto.AgentChatDto
import app.notesmcp.android.data.remote.dto.AgentChatListDto
import app.notesmcp.android.data.remote.dto.AgentChatMemberDto
import app.notesmcp.android.data.remote.dto.AgentChatPostDto
import app.notesmcp.android.data.remote.dto.AgentChatSearchDto
import app.notesmcp.android.data.remote.dto.AgentChatStepDto
import app.notesmcp.android.data.remote.dto.AgentChatViewDto
import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatAsking
import app.notesmcp.android.domain.model.ChatAutomation
import app.notesmcp.android.domain.model.ChatKind
import app.notesmcp.android.domain.model.ChatList
import app.notesmcp.android.domain.model.ChatMember
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.domain.model.ChatPost
import app.notesmcp.android.domain.model.ChatSearchHit
import app.notesmcp.android.domain.model.ChatView
import app.notesmcp.android.domain.model.HeldMessage
import app.notesmcp.android.domain.model.HeldReason
import app.notesmcp.android.domain.model.MessageStatus
import app.notesmcp.android.domain.model.Recipient
import app.notesmcp.android.domain.model.StepOutcome
import app.notesmcp.android.domain.model.ToolAsk
import app.notesmcp.android.domain.model.TurnProgress
import app.notesmcp.android.domain.model.TurnStep
import app.notesmcp.android.domain.model.UnreadAnswer
import java.time.Instant
import java.time.OffsetDateTime

fun AgentChatListDto.toChatList() = ChatList(
    recent.map { it.toChat() },
    older.map { it.toChat() },
    allowed,
    archived.map { it.toChat() },
    held.map { HeldMessage(it.messageId, it.chatId, it.chatTitle, it.author, it.to, it.body, it.hopLimit) }
)

fun AgentChatSearchDto.toHits() = items.map {
    ChatSearchHit(it.chatId, it.chatTitle, it.archived, it.postId, it.author, instantOf(it.createdAt), it.snippet)
}

fun AgentChatMemberDto.toMember() = ChatMember(
    prefix,
    name,
    agentId,
    state?.let(::stateOf),
    stateText,
    workdir,
    waitingFor,
    stateSince?.let(::instantOf),
    resumeAt?.let(::instantOf),
    role,
    about
)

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
    pausedByYou = pausedByYou,
    archived = archived,
    members = members.map { it.toMember() },
    lastActivityAt = lastActivityAt?.let(::instantOf),
    preview = preview,
    previewAuthor = previewAuthor,
    waiting = waiting,
    unread = unread,
    unreadAnswer = unreadAnswer?.let { UnreadAnswer(it.id, instantOf(it.at), it.author, it.preview) },
    asking = asking?.toChatAsking(),
    automation = automation?.let { ChatAutomation(it.id, it.name) }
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
    steps = steps,
    afterRestart = afterRestart,
    stopped = stopped,
    tookS = tookS,
    hopLimit = hopLimit,
    run = run?.toRunPage()
)

fun AgentChatAskDto.toAsk() = ToolAsk(id, label, detail)

fun AgentChatStepDto.toStep() = TurnStep(
    id = id,
    label = label,
    outcome = when (outcome) {
        "running" -> StepOutcome.RUNNING
        "done" -> StepOutcome.DONE
        "failed" -> StepOutcome.FAILED
        "stopped" -> StepOutcome.STOPPED
        else -> StepOutcome.UNKNOWN
    },
    helper = kind == "helper",
    parent = parent
)

fun AgentChatViewDto.toChatView() = ChatView(
    chat = chat.toChat(),
    posts = posts.map { it.toPost() },
    queued = queued.map { it.toPost() },
    held = held,
    progress = progress.map { p ->
        TurnProgress(
            p.agentId,
            p.turnId,
            p.chatId,
            p.text,
            p.thinking,
            p.steps.map { it.toStep() },
            p.moreSteps,
            p.part,
            p.stableLines,
            p.asking?.toAsk()
        )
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
    "stopped" -> MessageStatus.STOPPED
    else -> MessageStatus.UNKNOWN
}

internal fun instantOf(iso: String): Instant = OffsetDateTime.parse(iso).toInstant()

private fun stateOf(value: String) = when (value) {
    "starting" -> AgentState.STARTING
    "idle" -> AgentState.IDLE
    "working" -> AgentState.WORKING
    "limited" -> AgentState.LIMITED
    "stopped" -> AgentState.STOPPED
    "failed" -> AgentState.FAILED
    "removed" -> AgentState.REMOVED
    else -> AgentState.UNKNOWN
}

internal fun AgentChatAskingDto.toChatAsking() = ChatAsking(id, author, label, instantOf(at))
