package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.format.newChatAgents
import app.notesmcp.android.domain.model.ActorKind
import app.notesmcp.android.domain.model.AgentKey
import app.notesmcp.android.domain.model.AgentRule
import app.notesmcp.android.domain.model.AgentsOverview
import app.notesmcp.android.domain.model.AgentsView
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatList
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.domain.model.GroupsView
import app.notesmcp.android.domain.model.HeldMessage
import app.notesmcp.android.domain.model.KeyScope
import app.notesmcp.android.domain.model.RunsView
import app.notesmcp.android.domain.model.UsageReadings
import app.notesmcp.android.ui.common.FieldRow
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.HeaderIconButton
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.WhileVisible
import app.notesmcp.android.ui.common.dateTime
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.SwitchRow
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.LocalTabSlide
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.designsystem.tokens.rememberTabSlide
import app.notesmcp.android.ui.feature.projects.CatalogActionsViewModel
import app.notesmcp.android.ui.feature.projects.CatalogEvent
import app.notesmcp.android.ui.feature.projects.CatalogToast
import app.notesmcp.android.ui.feature.projects.CatalogUiState
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.conflate

/** What the chat list on the Agents screen reads and does. */
class AgentChatsInput(
    val chats: ResourceViewModel<ChatList>,
    /** Chat changes from the live stream; each one reads the list again. */
    val changes: Flow<Unit>,
    val createGroup: suspend (String, List<String>, ChatMode) -> AppResult<Chat>,
    val onOpen: (String) -> Unit,
    val directory: DirectoryInput,
    val search: ChatSearchInput? = null,
    /** Adding an agent; a key that may not manage agents has none. */
    val newAgent: NewAgentInput? = null
)

/** The agents' and groups' cards, the runs of automations, their live use, and where each leads. */
class DirectoryInput(
    val agents: ResourceViewModel<AgentsView>,
    val groups: ResourceViewModel<GroupsView>,
    val runs: ResourceViewModel<RunsView>,
    val usage: Flow<UsageReadings>,
    val onOpenAgent: (String) -> Unit,
    val onOpenGroup: (String) -> Unit,
    val runActions: RunListActions
)

/** The chats with agents, then which keys have connected, what each may do, and the rules that hold changes. */
@Composable
fun AgentsRoute(
    viewModel: ResourceViewModel<AgentsOverview>,
    catalog: CatalogActionsViewModel,
    chats: AgentChatsInput,
    onOpenKeys: () -> Unit,
    modifier: Modifier = Modifier
) {
    val catalogState by catalog.state.collectAsStateWithLifecycle()
    val chatState by chats.chats.state.collectAsStateWithLifecycle()
    val agentsState by chats.directory.agents.state.collectAsStateWithLifecycle()
    val groupsState by chats.directory.groups.state.collectAsStateWithLifecycle()
    val runsState by chats.directory.runs.state.collectAsStateWithLifecycle()
    val readings by chats.directory.usage.collectAsStateWithLifecycle(initialValue = null)
    var tab by rememberSaveable { mutableStateOf(DirectoryTab.AGENTS) }
    var showOlder by rememberSaveable { mutableStateOf(false) }
    var showArchived by rememberSaveable { mutableStateOf(false) }
    var creating by rememberSaveable { mutableStateOf(false) }
    var addingAgent by rememberSaveable { mutableStateOf(false) }
    val declining = rememberDeclineTarget((chatState as? ResourceState.Content)?.value?.held.orEmpty())
    // The search looks in the tab shown, and keeps its text when the tab changes.
    val search = chats.search?.let { rememberChatSearch(it, tab.within) }
    val slide = rememberTabSlide(tab.ordinal)
    WhileVisible(chats.chats) { chats.chats.keepFresh() }
    WhileVisible(chats.directory.agents) { chats.directory.agents.keepFresh() }
    WhileVisible(chats.directory.groups) { chats.directory.groups.keepFresh() }
    WhileVisible(chats.directory.runs) { chats.directory.runs.keepFresh() }
    LaunchedEffect(chats.changes) {
        // Several changes in a burst read the lists once.
        chats.changes.conflate().collect {
            chats.chats.refreshNow()
            chats.directory.agents.refreshNow()
            chats.directory.groups.refreshNow()
            chats.directory.runs.refreshNow()
            delay(LIVE_SETTLE_MS)
        }
    }
    val actions = ChatListActions(
        onOpen = chats.onOpen,
        onNewChat = { creating = true },
        onRetry = chats.chats::refreshNow,
        onToggleOlder = { showOlder = !showOlder },
        onToggleArchived = { showArchived = !showArchived },
        onRestore = { catalog.onEvent(CatalogEvent.Run(CatalogAction.RestoreChat(it.id, it.title))) },
        held = HeldActions(
            onSend = { catalog.onEvent(CatalogEvent.Run(sendHeld(it))) },
            onDecline = declining::open,
            onOpen = chats.onOpen,
            enabled = !catalogState.busy
        ),
        onOpenHit = { hit -> chats.search?.onOpen(hit.chatId, hit.postId) }
    )
    Box(modifier) {
        CompositionLocalProvider(LocalTabSlide provides slide.modifier) {
            ResourceRoute(
                viewModel,
                stringResource(R.string.agents_title),
                headerEnd = {
                    HeaderIconButton(R.drawable.ic_settings, stringResource(R.string.agents_keys_and_rules), onOpenKeys)
                }
            ) { _ ->
                val directory = DirectoryContent(
                    tab = tab,
                    agents = agentsState,
                    groups = groupsState,
                    runs = runsState,
                    readings = readings,
                    actions = DirectoryActions(
                        onTab = { tab = it },
                        onAdd = { if (it == DirectoryTab.GROUPS) creating = true else addingAgent = true },
                        onOpenAgent = chats.directory.onOpenAgent,
                        onOpenGroup = chats.directory.onOpenGroup,
                        onRestoreGroup = {
                            catalog.onEvent(CatalogEvent.Run(CatalogAction.RestoreGroup(it.id, it.name)))
                        },
                        runs = chats.directory.runActions,
                        onRetry = {
                            chats.directory.agents.refreshNow()
                            chats.directory.groups.refreshNow()
                            chats.directory.runs.refreshNow()
                        }
                    )
                )
                chatList(chatState, ChatFolds(showOlder, showArchived), actions, directory, search)
            }
        }
        CatalogToast(catalogState.notice, catalog::onEvent, Modifier.align(Alignment.BottomCenter))
    }
    declining.message?.let { held ->
        DeclineDialog(held.author, held.to, !catalogState.busy, declining::close) { reason ->
            catalog.onEvent(CatalogEvent.Run(CatalogAction.DeclineHeld(held.messageId, held.author, held.to, reason)))
        }
    }
    val newAgent = chats.newAgent
    val created = stringResource(R.string.agents_new_agent_created)
    if (addingAgent && newAgent != null) {
        NewAgentDialog(
            newAgent,
            onCreated = { name ->
                addingAgent = false
                tab = DirectoryTab.AGENTS
                chats.directory.agents.refreshNow()
                chats.chats.refreshNow()
                catalog.onEvent(CatalogEvent.Say(created.format(name)))
            },
            onDismiss = { addingAgent = false }
        )
    }
    if (creating) {
        val list = (chatState as? ResourceState.Content)?.value
        val agents = list?.let { newChatAgents(it.recent + it.older) }.orEmpty()
        NewChatDialog(
            agents,
            chats.createGroup,
            onCreated = {
                creating = false
                chats.directory.groups.refreshNow()
                tab = DirectoryTab.GROUPS
                chats.onOpen(it.id)
            },
            onDismiss = { creating = false }
        )
    }
}

/** What the search box looks in on this tab, by the server's name. */
private val DirectoryTab.within: String get() = name.lowercase()

/** Sends [held] at once; a single one is named in the toast the way the chat names it. */
internal fun sendHeld(held: List<HeldMessage>): CatalogAction.SendHeld {
    val first = held.first()
    return CatalogAction.SendHeld(held.map { it.messageId }, first.to, preview(first.body))
}

internal fun LazyListScope.agentContent(
    overview: AgentsOverview,
    catalogState: CatalogUiState,
    onCatalog: (CatalogEvent) -> Unit
) {
    run {
        item(key = "summary") {
            FieldRow(stringResource(R.string.agents_pending), overview.pendingReview.toString())
            FieldRow(stringResource(R.string.agents_changes_week), overview.changesWeek.toString())
        }
        item(key = "keys-title") {
            SectionHeader(stringResource(R.string.agents_keys), count = overview.keys.size.toString())
        }
        items(overview.keys.size, key = { "key:${overview.keys[it].prefix}" }, contentType = { "key" }) { index ->
            AgentKeyRow(overview.keys[index])
        }
        item(key = "rules-title") { SectionHeader(stringResource(R.string.agents_rules)) }
        items(overview.rules.size, key = { "rule:${overview.rules[it].rule}" }, contentType = { "rule" }) { index ->
            val rule = overview.rules[index]
            RuleRow(rule, catalogState, onCatalog)
        }
    }
}

private fun KeyScope?.label(): Int = when (this) {
    KeyScope.READ -> R.string.settings_scope_read
    KeyScope.WRITE -> R.string.settings_scope_write
    KeyScope.ADMIN -> R.string.settings_scope_admin
    null -> R.string.settings_scope_unknown
}

/** A review rule as one 56 dp switch row. Only an admin key can change it; others see it dimmed and are told why. */
@Composable
private fun RuleRow(rule: AgentRule, state: CatalogUiState, onCatalog: (CatalogEvent) -> Unit) {
    Guarded(state.adminAvailable, { onCatalog(CatalogEvent.TappedAdminOnly) }) {
        SwitchRow(
            label = rule.label,
            checked = rule.enabled,
            onCheckedChange = { onCatalog(CatalogEvent.Run(CatalogAction.SetRule(rule.rule, it, rule.label))) },
            modifier = Modifier.padding(horizontal = Spacing.lg),
            enabled = state.adminAvailable
        )
    }
}

/** Whether a key is an AI tool (its changes can be held for review) or a person's app, as the web's badge says. */
internal fun ActorKind.keyKindRes(): Int? = when (this) {
    ActorKind.AGENT -> R.string.agents_key_ai
    ActorKind.PERSON -> R.string.agents_key_person
    else -> null
}

@Composable
private fun AgentKeyRow(key: AgentKey) {
    Column(
        Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        verticalArrangement = Arrangement.spacedBy(Spacing.xs)
    ) {
        Row(horizontalArrangement = Arrangement.spacedBy(Spacing.md), verticalAlignment = Alignment.CenterVertically) {
            AppText(key.label.ifBlank { key.prefix }, modifier = Modifier.weight(1f), style = AppTheme.type.bodyStrong)
            AppText(key.prefix, style = AppTheme.type.mono, color = AppTheme.colors.ink3)
        }
        MutedText(
            listOfNotNull(
                key.kind.keyKindRes()?.let { stringResource(it) },
                stringResource(key.scope.label()),
                stringResource(R.string.agents_changes, key.changesToday, key.changesWeek),
                key.lastUsedAt?.let { stringResource(R.string.agents_last_used, dateTime(it)) }
            ).joinToString(" · "),
            // The row already has the page margin.
            inset = 0.dp
        )
        if (key.reach.isNotBlank()) MutedText(stringResource(R.string.agents_reaches, key.reach), inset = 0.dp)
    }
}
