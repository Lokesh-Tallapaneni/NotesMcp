package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import app.notesmcp.android.R
import app.notesmcp.android.domain.format.cpuPercent
import app.notesmcp.android.domain.format.memoryText
import app.notesmcp.android.domain.model.AgentCard
import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.AgentsView
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.GroupCard
import app.notesmcp.android.domain.model.GroupsView
import app.notesmcp.android.domain.model.Usage
import app.notesmcp.android.domain.model.UsageReadings
import app.notesmcp.android.ui.common.ErrorState
import app.notesmcp.android.ui.common.LoadingRows
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.TabItem
import app.notesmcp.android.ui.designsystem.components.TabStrip
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.designsystem.tokens.rowMotion

/** Which list the Agents screen shows: the agents this server runs, or the groups of them. */
enum class DirectoryTab { AGENTS, GROUPS }

/** The Agents | Groups lists: what they show, and where a card leads. */
internal class DirectoryContent(
    val tab: DirectoryTab,
    val agents: ResourceState<AgentsView>,
    val groups: ResourceState<GroupsView>,
    /** The latest live reading; it replaces the numbers the lists were read with while it lasts. */
    val readings: UsageReadings?,
    val actions: DirectoryActions
)

/** What the tabs, the add button and the cards do. */
internal class DirectoryActions(
    val onTab: (DirectoryTab) -> Unit,
    /** New agent on Agents, New group on Groups. */
    val onAdd: (DirectoryTab) -> Unit,
    val onOpenAgent: (String) -> Unit,
    val onOpenGroup: (String) -> Unit,
    val onRestoreGroup: (GroupCard) -> Unit,
    val onRetry: () -> Unit
)

/** "CPU 12% · 210 MB", as the web words it. */
@Composable
internal fun usageText(usage: Usage): String =
    stringResource(R.string.agents_usage, cpuPercent(usage), memoryText(usage.memoryBytes))

/** "3 conversations · 1 running". */
@Composable
internal fun conversationsLine(total: Int, running: Int): String {
    val count = pluralStringResource(R.plurals.agents_conversations, total, total)
    return if (running > 0) stringResource(R.string.agents_conversations_running, count, running) else count
}

/** The tab strip, each tab named with how many it holds; the search box and that tab's add button sit under it. */
internal fun LazyListScope.directoryTabs(content: DirectoryContent, search: ChatSearchState?) {
    item(key = "directory-tabs", contentType = "tabs") {
        val agents = (content.agents as? ResourceState.Content)?.value?.agents?.size
        val groups = (content.groups as? ResourceState.Content)?.value?.groups?.size
        TabStrip(
            tabs = listOf(
                TabItem(DirectoryTab.AGENTS.name, stringResource(R.string.agents_tab_agents), agents),
                TabItem(DirectoryTab.GROUPS.name, stringResource(R.string.agents_tab_groups), groups)
            ),
            selectedKey = content.tab.name,
            onSelect = { content.actions.onTab(DirectoryTab.valueOf(it)) },
            modifier = Modifier.padding(horizontal = Spacing.lg)
        )
    }
    item(key = "directory-tools", contentType = "tools") {
        val tab = content.tab
        ListTools(
            search = search,
            placeholder = stringResource(
                if (tab == DirectoryTab.GROUPS) R.string.agents_search_groups else R.string.agents_search_agents
            ),
            add = stringResource(
                if (tab ==
                    DirectoryTab.GROUPS
                ) {
                    R.string.agents_chat_new
                } else {
                    R.string.agents_add_agent
                }
            ),
            onAdd = { content.actions.onAdd(tab) }
        )
    }
}

/** The search box and, beside it, the one add button of what the list shows. */
@Composable
internal fun ListTools(search: ChatSearchState?, placeholder: String, add: String?, onAdd: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().padding(start = Spacing.lg, end = Spacing.sm, top = Spacing.xs, bottom = Spacing.xs),
        horizontalArrangement = Arrangement.spacedBy(Spacing.xs),
        verticalAlignment = Alignment.CenterVertically
    ) {
        if (search != null) ChatSearchField(search, placeholder, Modifier.weight(1f)) else Box(Modifier.weight(1f))
        add?.let { AppButton(it, onAdd, style = ButtonStyle.QUIET, iconRes = R.drawable.ic_plus) }
    }
}

/** The agents' cards (and chats under no agent) or the groups' cards. */
internal fun LazyListScope.directory(content: DirectoryContent, folds: ChatFolds, actions: ChatListActions) {
    when (content.tab) {
        DirectoryTab.AGENTS -> agentCards(content, folds, actions)
        DirectoryTab.GROUPS -> groupCards(content, folds, actions)
    }
}

/** While searching: the agents or groups of the tab whose names match [query], under a count. */
internal fun LazyListScope.directoryMatches(content: DirectoryContent, query: String): Int {
    val readings = content.readings
    return when (content.tab) {
        DirectoryTab.AGENTS -> {
            val view = (content.agents as? ResourceState.Content)?.value ?: return 0
            val found = view.agents.filter { nameMatches(query, it.agent.name, it.agent.role, it.runtimeLabel) }
            if (found.isNotEmpty()) {
                item(key = "match-agents") { MatchLabel(stringResource(R.string.agents_tab_agents), found.size) }
            }
            items(found.size, key = { "match-agent:${found[it].agent.prefix}" }, contentType = { "agent" }) {
                val card = found[it]
                val usage = if (readings != null) card.agent.agentId?.let(readings.byAgent::get) else card.usage
                AgentCardRow(card, usage) { card.agent.agentId?.let(content.actions.onOpenAgent) }
            }
            found.size
        }
        DirectoryTab.GROUPS -> {
            val view = (content.groups as? ResourceState.Content)?.value ?: return 0
            val found = view.groups.filter { g ->
                nameMatches(query, g.name) ||
                    g.members.any { nameMatches(query, it.name) }
            }
            if (found.isNotEmpty()) {
                item(key = "match-groups") { MatchLabel(stringResource(R.string.agents_tab_groups), found.size) }
            }
            items(found.size, key = { "match-group:${found[it].id}" }, contentType = { "group" }) {
                GroupCardRow(found[it]) { content.actions.onOpenGroup(found[it].id) }
            }
            found.size
        }
    }
}

private fun LazyListScope.agentCards(content: DirectoryContent, folds: ChatFolds, actions: ChatListActions) {
    when (val state = content.agents) {
        ResourceState.Loading -> item(key = "agents-loading") { LoadingRows(rows = LOADING_CARDS) }
        is ResourceState.Error -> item(key = "agents-error") { ErrorState(state.error, content.actions.onRetry) }
        is ResourceState.Content -> agentsView(state.value, content, folds, actions)
    }
}

private fun LazyListScope.agentsView(
    view: AgentsView,
    content: DirectoryContent,
    folds: ChatFolds,
    actions: ChatListActions
) {
    val readings = content.readings
    items(view.agents.size, key = { "agent:${view.agents[it].agent.prefix}" }, contentType = { "agent" }) {
        val card = view.agents[it]
        val id = card.agent.agentId
        // A live reading wins; without one the numbers the list was read with stand.
        val usage = if (readings != null) id?.let(readings.byAgent::get) else card.usage
        AgentCardRow(card, usage, rowMotion()) { id?.let(content.actions.onOpenAgent) }
    }
    otherChats(view.others, folds, actions)
    val total = if (readings != null) readings.total else view.usage
    total?.let {
        item(key = "agents-usage") { MutedText(stringResource(R.string.agents_all_usage, usageText(it))) }
    }
}

/** Chats under no agent this server runs (a removed agent, a session you run yourself), folded away. */
private fun LazyListScope.otherChats(others: List<Chat>, folds: ChatFolds, actions: ChatListActions) {
    if (others.isEmpty()) return
    item(key = "agents-others") {
        FoldToggle(R.string.agents_others, others.size, folds.older, actions.onToggleOlder)
    }
    if (!folds.older) return
    items(others.size, key = { "other:${others[it].id}" }, contentType = { "chat" }) {
        ChatRow(others[it]) { actions.onOpen(others[it].id) }
    }
}

private fun LazyListScope.groupCards(content: DirectoryContent, folds: ChatFolds, actions: ChatListActions) {
    when (val state = content.groups) {
        ResourceState.Loading -> item(key = "groups-loading") { LoadingRows(rows = LOADING_CARDS) }
        is ResourceState.Error -> item(key = "groups-error") { ErrorState(state.error, content.actions.onRetry) }
        is ResourceState.Content -> {
            val view = state.value
            if (view.groups.isEmpty() && view.archived.isEmpty()) {
                item(key = "groups-none") { MutedText(stringResource(R.string.agents_groups_none)) }
            }
            items(view.groups.size, key = { "group:${view.groups[it].id}" }, contentType = { "group" }) {
                GroupCardRow(view.groups[it], rowMotion()) { content.actions.onOpenGroup(view.groups[it].id) }
            }
            archivedGroups(view.archived, folds, actions, content.actions.onRestoreGroup)
        }
    }
}

private fun LazyListScope.archivedGroups(
    archived: List<GroupCard>,
    folds: ChatFolds,
    actions: ChatListActions,
    onRestore: (GroupCard) -> Unit
) {
    if (archived.isEmpty()) return
    item(key = "groups-archived") {
        FoldToggle(R.string.agents_groups_archived, archived.size, folds.archived, actions.onToggleArchived)
    }
    if (!folds.archived) return
    items(archived.size, key = { "archived-group:${archived[it].id}" }) {
        ArchivedGroupRow(archived[it]) { onRestore(archived[it]) }
    }
}

/**
 * An agent: its latest message, what it does ("Role · Runtime"), then one line of figures: how many of its
 * conversations run and what they use, or its state when it is not running and how many conversations it has.
 */
@Composable
private fun AgentCardRow(card: AgentCard, usage: Usage?, modifier: Modifier = Modifier, onOpen: () -> Unit) {
    val member = card.agent
    val figures = if (card.running > 0) {
        listOfNotNull(
            stringResource(R.string.agents_running_of, card.running, card.conversations),
            usage?.let {
                usageText(it)
            }
        )
    } else {
        val running = member.state == AgentState.IDLE || member.state == AgentState.WORKING
        listOfNotNull(memberState(member).takeUnless { running }, conversationsLine(card.conversations, 0))
    }
    CardRow(
        CardText(
            title = member.name,
            unread = card.unread,
            lines = listOfNotNull(
                card.preview?.let(::preview),
                listOfNotNull(member.role, card.runtimeLabel).joinToString(" · "),
                figures.joinToString(" · ")
            ),
            at = card.lastActivityAt?.let { postTime(it) },
            waiting = card.waiting
        ),
        mark = { AgentStateMark(member.state ?: AgentState.UNKNOWN) },
        modifier = modifier,
        onOpen = onOpen
    )
}

/** A group: its latest message (or nothing), then who is in it and how many conversations it has and runs. */
@Composable
private fun GroupCardRow(group: GroupCard, modifier: Modifier = Modifier, onOpen: () -> Unit) {
    val names = group.members.joinToString(", ") { it.name }
    val latest = group.preview?.let(::preview)?.let { text ->
        when (val author = group.previewAuthor) {
            null -> text
            YOU -> stringResource(R.string.agents_chat_you_said, text)
            else -> stringResource(R.string.agents_chat_someone_said, author, text)
        }
    }
    CardRow(
        CardText(
            title = group.name,
            unread = group.unread,
            lines = listOfNotNull(latest, "$names · ${conversationsLine(group.conversations, group.running)}"),
            at = group.lastActivityAt?.let { postTime(it) },
            waiting = group.waiting
        ),
        mark = null,
        modifier = modifier,
        onOpen = onOpen
    )
}

/** What a card says: its name, whether it is unread, its lines, when, and how many wait for you. */
private class CardText(
    val title: String,
    val unread: Boolean,
    val lines: List<String>,
    val at: String?,
    val waiting: Int
)

/** One card, read by TalkBack as one sentence in the order it is drawn. */
@Composable
private fun CardRow(text: CardText, mark: (@Composable () -> Unit)?, modifier: Modifier, onOpen: () -> Unit) {
    val title = text.title
    val unread = text.unread
    val lines = text.lines
    val waiting = text.waiting
    val unreadWord = stringResource(R.string.agents_chat_unread)
    val waitingWord = if (waiting > 0) stringResource(R.string.agents_chat_to_approve, waiting) else null
    val spoken = (listOf(title, unreadWord.takeIf { unread }) + lines + listOf(waitingWord, text.at))
        .filterNotNull()
        .joinToString(". ")
    Row(
        modifier.fillMaxWidth()
            .heightIn(min = Sizes.listRow)
            .clickable(onClick = onOpen)
            .semantics(mergeDescendants = true) {
                contentDescription = spoken
                role = Role.Button
            }
            .padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        horizontalArrangement = Arrangement.spacedBy(Spacing.md),
        verticalAlignment = Alignment.CenterVertically
    ) {
        mark?.invoke()
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(Spacing.xxs)) {
            Row(
                horizontalArrangement = Arrangement.spacedBy(Spacing.xs),
                verticalAlignment = Alignment.CenterVertically
            ) {
                if (unread) Box(Modifier.size(Spacing.sm).background(AppTheme.colors.accent, CircleShape))
                AppText(
                    title,
                    Modifier.weight(1f, fill = false),
                    style = if (unread) unreadTitle() else AppTheme.type.bodyStrong,
                    maxLines = 1
                )
            }
            lines.forEachIndexed { index, line -> RowDetail(line, maxLines = if (index == 0) 1 else Int.MAX_VALUE) }
        }
        Column(horizontalAlignment = Alignment.End, verticalArrangement = Arrangement.spacedBy(Spacing.xxs)) {
            text.at?.let { RowDetail(it) }
            if (waiting > 0) WaitingBadge(waiting)
        }
    }
}

@Composable
private fun ArchivedGroupRow(group: GroupCard, onRestore: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().heightIn(min = Sizes.touchTarget).padding(start = Spacing.lg, end = Spacing.sm),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalAlignment = Alignment.CenterVertically
    ) {
        AppText(group.name, Modifier.weight(1f), style = AppTheme.type.body, maxLines = 1)
        val named = stringResource(R.string.agents_chat_restore_named, group.name)
        AppButton(
            stringResource(R.string.action_restore),
            onRestore,
            Modifier.semantics { contentDescription = named },
            style = ButtonStyle.QUIET
        )
    }
}

private const val LOADING_CARDS = 3
