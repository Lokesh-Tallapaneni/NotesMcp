package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.format.shortFolder
import app.notesmcp.android.domain.model.AgentPage
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatSearchHit
import app.notesmcp.android.domain.model.ConversationRow
import app.notesmcp.android.domain.model.ConversationStart
import app.notesmcp.android.domain.model.GroupPage
import app.notesmcp.android.domain.model.NewConversation
import app.notesmcp.android.domain.model.UsageReadings
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.designsystem.components.ActionRow
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppRadio
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.LocalCloseDialog
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.designsystem.tokens.rowMotion
import app.notesmcp.android.ui.feature.projects.CatalogActionsViewModel
import app.notesmcp.android.ui.feature.projects.CatalogEvent
import app.notesmcp.android.ui.feature.projects.CatalogToast
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.conflate
import kotlinx.coroutines.launch

/** What a conversations page reads besides itself: chat changes, live use, and where a conversation opens. */
class ConversationsInput(
    val changes: Flow<Unit>,
    val usage: Flow<UsageReadings>,
    val onOpen: (String) -> Unit,
    val onBack: () -> Unit,
    /** Search in this agent's or group's conversations; null where search is not offered. */
    val search: ChatSearchInput? = null
)

/** One agent's conversations, the latest first, with New conversation; the archived ones folded. */
@Composable
fun AgentConversationsRoute(
    viewModel: ResourceViewModel<AgentPage>,
    catalog: CatalogActionsViewModel,
    input: ConversationsInput,
    start: suspend (String?, ConversationStart) -> AppResult<NewConversation>
) {
    var creating by rememberSaveable { mutableStateOf(false) }
    val state by viewModel.state.collectAsStateWithLifecycle()
    val agent = (state as? ResourceState.Content)?.value
    val page = conversationsPage(viewModel, input, agent?.card?.agent?.agentId?.let { "agent:$it" }) { creating = true }
    ConversationsFrame(catalog) {
        ResourceRoute(
            viewModel,
            agent?.card?.agent?.name ?: stringResource(R.string.agents_title),
            onBack = input.onBack,
            subtitle = { value ->
                val member = value.card.agent
                listOfNotNull(member.stateText, member.role, value.card.runtimeLabel).joinToString(" · ")
            }
        ) { value ->
            val member = value.card.agent
            val usage = page.readings?.let { r -> member.agentId?.let(r.byAgent::get) }
                ?: value.card.usage.takeIf { page.readings == null }
            val running = usage?.takeIf { value.card.running > 0 }
            val line: @Composable () -> String = {
                listOfNotNull(member.workdir?.let(::shortFolder), running?.let { usageText(it) }).joinToString(" · ")
            }
            conversations(line, value.conversations, value.archived, page, catalog)
        }
    }
    val startedWords = startedText()
    if (creating && agent != null) {
        val card = agent.card
        NewConversationDialog(
            title = stringResource(R.string.agents_conversation_new_with, card.agent.name),
            latest = agent.conversations.firstOrNull()?.title,
            cannot = if (card.canRemember) {
                null
            } else {
                stringResource(R.string.agents_conversation_cannot_remember, card.runtimeLabel)
            },
            start = start,
            onStarted = { made ->
                creating = false
                started(made, viewModel, catalog, input, startedWords)
            },
            onDismiss = { creating = false }
        )
    }
}

/** "Started: <title>", the same words as the web. */
@Composable
private fun startedText(): (String) -> String {
    val pattern = stringResource(R.string.notice_agent_started)
    return { title -> pattern.format(title) }
}

/** A conversation started: the toast names it, the page reads again and the conversation opens. */
private fun started(
    made: NewConversation,
    viewModel: ResourceViewModel<*>,
    catalog: CatalogActionsViewModel,
    input: ConversationsInput,
    words: (String) -> String
) {
    catalog.onEvent(CatalogEvent.Say(words(made.chat.title)))
    viewModel.refreshNow()
    input.onOpen(made.chat.id)
}

/** One group's conversations; a group archived elsewhere offers no new one. */
@Composable
fun GroupConversationsRoute(
    viewModel: ResourceViewModel<GroupPage>,
    catalog: CatalogActionsViewModel,
    input: ConversationsInput,
    start: suspend (String?, ConversationStart) -> AppResult<NewConversation>
) {
    var creating by rememberSaveable { mutableStateOf(false) }
    val state by viewModel.state.collectAsStateWithLifecycle()
    val group = (state as? ResourceState.Content)?.value
    val adds = group?.card?.archived == false
    val within = group?.card?.id?.let { "group:$it" }
    val page = conversationsPage(viewModel, input, within, adding = adds) { creating = true }
    val groupLine = conversationsLine(group?.conversations?.size ?: 0, group?.card?.running ?: 0)
    ConversationsFrame(catalog) {
        ResourceRoute(
            viewModel,
            group?.card?.name ?: stringResource(R.string.agents_tab_groups),
            onBack = input.onBack,
            subtitle = { value ->
                listOf(value.card.members.joinToString(", ") { it.name }, groupLine).joinToString(" · ")
            }
        ) { value ->
            conversations(null, value.conversations, value.archived, page, catalog)
        }
    }
    val startedWords = startedText()
    if (creating && group != null) {
        val card = group.card
        NewConversationDialog(
            title = stringResource(R.string.agents_conversation_new_in, card.name),
            latest = group.conversations.firstOrNull()?.title,
            cannot = if (card.remembers.isEmpty()) stringResource(R.string.agents_conversation_none_remember) else null,
            start = start,
            onStarted = { made ->
                creating = false
                started(made, viewModel, catalog, input, startedWords)
            },
            onDismiss = { creating = false }
        )
    }
}

/**
 * What both pages keep while open: the fold, the live reading, the search in this page's conversations
 * ([within], the server's name for it), its New conversation, and a re-read on each chat change.
 */
private class PageState(
    val readings: UsageReadings?,
    val showArchived: Boolean,
    val onToggleArchived: () -> Unit,
    val onOpen: (String) -> Unit,
    val search: ChatSearchState?,
    val onNew: (() -> Unit)?,
    val onOpenHit: (ChatSearchHit) -> Unit
)

@Composable
private fun <D> conversationsPage(
    viewModel: ResourceViewModel<D>,
    input: ConversationsInput,
    within: String?,
    adding: Boolean = true,
    onNew: () -> Unit
): PageState {
    var showArchived by rememberSaveable { mutableStateOf(false) }
    val readings by input.usage.collectAsStateWithLifecycle(initialValue = null)
    val search = input.search?.takeIf { within != null }?.let { rememberChatSearch(it, within) }
    LaunchedEffect(input.changes) {
        input.changes.conflate().collect {
            viewModel.refreshNow()
            delay(LIVE_SETTLE_MS)
        }
    }
    return PageState(
        readings,
        showArchived,
        { showArchived = !showArchived },
        input.onOpen,
        search,
        onNew.takeIf { adding },
        { hit -> input.search?.onOpen?.invoke(hit.chatId, hit.postId) }
    )
}

@Composable
private fun ConversationsFrame(catalog: CatalogActionsViewModel, content: @Composable () -> Unit) {
    val catalogState by catalog.state.collectAsStateWithLifecycle()
    Box {
        content()
        CatalogToast(catalogState.notice, catalog::onEvent, Modifier.align(Alignment.BottomCenter))
    }
}

/**
 * [line] (the agent's folder and use, under the title the top bar shows), the search box with New
 * conversation, then the conversations, or what matches while searching.
 */
private fun LazyListScope.conversations(
    line: (@Composable () -> String)?,
    rows: List<ConversationRow>,
    archived: List<Chat>,
    page: PageState,
    catalog: CatalogActionsViewModel
) {
    conversationTools(line, page)
    val search = page.search
    if (search?.active == true) {
        chatSearchResults(search, { conversationMatches(rows, search.text, page) }, page.onOpenHit)
        return
    }
    conversationRows(rows, archived, page, catalog)
}

/** The agent's folder and use under the title, then the search box with New conversation. */
private fun LazyListScope.conversationTools(line: (@Composable () -> String)?, page: PageState) {
    if (line != null) {
        item(key = "conversations-line") {
            val text = line()
            if (text.isNotBlank()) Box(Modifier.fillMaxWidth().padding(horizontal = Spacing.lg)) { RowDetail(text) }
        }
    }
    item(key = "conversations-tools") {
        ListTools(
            page.search,
            stringResource(R.string.agents_search_conversations),
            page.onNew?.let { stringResource(R.string.agents_conversation_new) },
            onAdd = { page.onNew?.invoke() }
        )
    }
}

private fun LazyListScope.conversationRows(
    rows: List<ConversationRow>,
    archived: List<Chat>,
    page: PageState,
    catalog: CatalogActionsViewModel
) {
    if (rows.isEmpty()) {
        item(key = "conversations-none") {
            MutedText(stringResource(R.string.agents_conversations_none))
        }
    }
    items(rows.size, key = { "conversation:${rows[it].chat.id}" }, contentType = { "chat" }) {
        val row = rows[it]
        ChatRow(row.chat, conversationNote(row, page.readings), rowMotion(), title = row.title) {
            page.onOpen(row.chat.id)
        }
    }
    archivedChats(
        archived,
        page.showArchived,
        ChatListActions(
            onOpen = page.onOpen,
            onNewChat = {},
            onRetry = {},
            onToggleOlder = {},
            onToggleArchived = page.onToggleArchived,
            onRestore = { catalog.onEvent(CatalogEvent.Run(CatalogAction.RestoreChat(it.id, it.title))) }
        )
    )
}

/** The conversations whose titles match [query], under a count; answers how many. */
private fun LazyListScope.conversationMatches(rows: List<ConversationRow>, query: String, page: PageState): Int {
    val found = rows.filter { nameMatches(query, it.title) }
    if (found.isEmpty()) return 0
    item(key = "match-conversations") {
        MatchLabel(stringResource(R.string.agents_search_conversations), found.size)
    }
    items(found.size, key = { "match-conversation:${found[it].chat.id}" }, contentType = { "chat" }) {
        val row = found[it]
        ChatRow(row.chat, conversationNote(row, page.readings), title = row.title) { page.onOpen(row.chat.id) }
    }
    return found.size
}

/** "Running" with its CPU and memory once read, or that it waits for a free slot; nothing when it is stopped. */
@Composable
private fun conversationNote(row: ConversationRow, readings: UsageReadings?): String? {
    val running = row.running || (readings?.byChat?.containsKey(row.chat.id) == true)
    val usage = (readings?.byChat?.get(row.chat.id) ?: row.usage.takeIf { readings == null })?.takeIf { running }
    return when {
        usage != null -> stringResource(R.string.agents_conversation_running_use, usageText(usage))
        running -> stringResource(R.string.agents_conversation_running)
        row.waitingForRoom -> stringResource(R.string.agents_conversation_waits)
        else -> null
    }
}

/**
 * New conversation: an optional title, then Fresh (the default) or Remembering the last one. [cannot] says why
 * remembering is not offered; a refusal stays in the dialog so the title typed is kept.
 */
@Composable
internal fun NewConversationDialog(
    title: String,
    latest: String?,
    cannot: String?,
    start: suspend (String?, ConversationStart) -> AppResult<NewConversation>,
    onStarted: (NewConversation) -> Unit,
    onDismiss: () -> Unit
) {
    var name by rememberSaveable { mutableStateOf("") }
    var how by rememberSaveable { mutableStateOf(ConversationStart.FRESH) }
    var error by remember { mutableStateOf<AppError?>(null) }
    var saving by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    AppDialog(title, onDismiss) {
        AppTextField(
            name,
            { name = it.take(MAX_TITLE) },
            label = stringResource(R.string.agents_conversation_title),
            placeholder = stringResource(R.string.agents_conversation_title_hint)
        )
        RowDetail(stringResource(R.string.agents_conversation_title_note))
        AppText(stringResource(R.string.agents_conversation_start), style = AppTheme.type.captionLabel)
        StartChoice(
            stringResource(R.string.agents_conversation_fresh),
            stringResource(R.string.agents_conversation_fresh_note),
            selected = how == ConversationStart.FRESH,
            enabled = true
        ) { how = ConversationStart.FRESH }
        StartChoice(
            latest?.let { stringResource(R.string.agents_conversation_remember_named, it) }
                ?: stringResource(R.string.agents_conversation_remember),
            stringResource(R.string.agents_conversation_remember_note),
            selected = how == ConversationStart.REMEMBER,
            enabled = cannot == null
        ) { how = ConversationStart.REMEMBER }
        cannot?.let { RowDetail(it) }
        error?.let { AppText(it.message(), color = AppTheme.colors.signal, style = AppTheme.type.secondary) }
        val close = LocalCloseDialog.current ?: onDismiss
        ActionRow {
            AppButton(stringResource(R.string.action_cancel), close, style = ButtonStyle.QUIET)
            AppButton(
                stringResource(R.string.agents_conversation_go),
                onClick = {
                    if (!saving) {
                        saving = true
                        scope.launch {
                            when (val result = start(name.trim().ifEmpty { null }, how)) {
                                is AppResult.Success -> onStarted(result.value)
                                is AppResult.Failure -> error = result.error
                            }
                            saving = false
                        }
                    }
                },
                style = ButtonStyle.PRIMARY,
                loading = saving
            )
        }
    }
}

@Composable
private fun StartChoice(label: String, note: String, selected: Boolean, enabled: Boolean, onPick: () -> Unit) {
    Row(horizontalArrangement = Arrangement.spacedBy(Spacing.sm), verticalAlignment = Alignment.CenterVertically) {
        AppRadio(selected, onPick, enabled = enabled, label = label)
        Column(Modifier.weight(1f)) {
            AppText(
                label,
                style = AppTheme.type.bodyStrong,
                color = if (enabled) AppTheme.colors.ink else AppTheme.colors.ink3
            )
            RowDetail(note)
        }
    }
}

private const val LIVE_SETTLE_MS = 300L
private const val MAX_TITLE = 80
