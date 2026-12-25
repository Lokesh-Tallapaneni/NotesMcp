package app.notesmcp.android.data.mapper

import app.notesmcp.android.data.remote.dto.AgentConversationLimitsDto
import app.notesmcp.android.data.remote.dto.AgentConversationRowDto
import app.notesmcp.android.data.remote.dto.AgentGroupPageDto
import app.notesmcp.android.data.remote.dto.AgentGroupRowDto
import app.notesmcp.android.data.remote.dto.AgentGroupsViewDto
import app.notesmcp.android.data.remote.dto.AgentNewConversationDto
import app.notesmcp.android.data.remote.dto.AgentPageDto
import app.notesmcp.android.data.remote.dto.AgentRowDto
import app.notesmcp.android.data.remote.dto.AgentSessionCreateRequestDto
import app.notesmcp.android.data.remote.dto.AgentSessionsFormDto
import app.notesmcp.android.data.remote.dto.AgentUsageDto
import app.notesmcp.android.data.remote.dto.AgentUsageEventDto
import app.notesmcp.android.data.remote.dto.AgentsViewDto
import app.notesmcp.android.domain.model.AgentCard
import app.notesmcp.android.domain.model.AgentPage
import app.notesmcp.android.domain.model.AgentsView
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.domain.model.ConversationLimits
import app.notesmcp.android.domain.model.ConversationRow
import app.notesmcp.android.domain.model.GroupCard
import app.notesmcp.android.domain.model.GroupPage
import app.notesmcp.android.domain.model.GroupsView
import app.notesmcp.android.domain.model.HeldMessage
import app.notesmcp.android.domain.model.NewAgent
import app.notesmcp.android.domain.model.NewAgentForm
import app.notesmcp.android.domain.model.NewConversation
import app.notesmcp.android.domain.model.RuntimeChoice
import app.notesmcp.android.domain.model.Usage
import app.notesmcp.android.domain.model.UsageReadings

fun AgentUsageDto.toUsage() = Usage(cpuPercent, memoryBytes)

fun AgentConversationLimitsDto.toLimits() = ConversationLimits(idleMinutes, atOnce)

fun AgentConversationRowDto.toRow() =
    ConversationRow(chat.toChat(), title, running, waitingForRoom, usage?.toUsage())

fun AgentRowDto.toCard() = AgentCard(
    agent = agent.toMember(),
    runtimeLabel = runtimeLabel,
    conversations = conversations,
    running = running,
    waiting = waiting,
    unread = unread,
    lastActivityAt = lastActivityAt?.let(::instantOf),
    preview = preview,
    canRemember = canRemember,
    usage = usage?.toUsage()
)

fun AgentsViewDto.toAgentsView() = AgentsView(
    agents = agents.map { it.toCard() },
    held = held.map { HeldMessage(it.messageId, it.chatId, it.chatTitle, it.author, it.to, it.body, it.hopLimit) },
    limits = limits.toLimits(),
    usage = usage?.toUsage(),
    others = others.map { it.toChat() }
)

fun AgentPageDto.toAgentPage() =
    AgentPage(agent.toCard(), conversations.map { it.toRow() }, archived.map { it.toChat() }, rememberFrom)

fun AgentGroupRowDto.toGroupCard() = GroupCard(
    id = id,
    name = name,
    mode = if (mode == "auto") ChatMode.AUTO else ChatMode.APPROVE,
    archived = archived,
    members = members.map { it.toMember() },
    conversations = conversations,
    running = running,
    waiting = waiting,
    unread = unread,
    lastActivityAt = lastActivityAt?.let(::instantOf),
    preview = preview,
    previewAuthor = previewAuthor,
    remembers = remembers
)

fun AgentGroupsViewDto.toGroupsView() = GroupsView(groups.map { it.toGroupCard() }, archived.map { it.toGroupCard() })

fun AgentGroupPageDto.toGroupPage() =
    GroupPage(group.toGroupCard(), conversations.map { it.toRow() }, archived.map { it.toChat() })

fun AgentNewConversationDto.toNewConversation() = NewConversation(chat.toChat(), fresh)

/** Sums one live reading per agent and per chat; a group's chat runs one process tree per member. */
fun AgentUsageEventDto.toReadings(): UsageReadings {
    val byChat = mutableMapOf<String, Usage>()
    agents.flatMap { it.conversations }.forEach { c ->
        val was = byChat[c.chat]
        byChat[c.chat] = Usage((was?.cpuPercent ?: 0.0) + c.cpuPercent, (was?.memoryBytes ?: 0L) + c.memoryBytes)
    }
    val total = agents.takeIf { it.isNotEmpty() }?.let { all ->
        Usage(all.sumOf { it.cpuPercent }, all.sumOf { it.memoryBytes })
    }
    return UsageReadings(agents.associate { it.agent to Usage(it.cpuPercent, it.memoryBytes) }, byChat, total)
}

fun AgentSessionsFormDto.toForm() = NewAgentForm(
    runtimes = runtimes.map { RuntimeChoice(it.runtime, it.label, it.available, it.reason, it.modes) },
    fullHere = fullHere,
    workdirs = workdirs,
    workdirExample = workdirExample
)

fun NewAgent.toRequest() = AgentSessionCreateRequestDto(
    name = name,
    runtime = runtime,
    workdir = workdir,
    permissionMode = mode,
    model = model,
    role = role
)
