package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.format.chatFolders
import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatKind
import app.notesmcp.android.domain.model.ChatList
import app.notesmcp.android.domain.model.ChatMember
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.domain.model.ChatSearchHit
import app.notesmcp.android.ui.common.ErrorState
import app.notesmcp.android.ui.common.LoadingRows
import app.notesmcp.android.ui.common.ResourceState
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.designsystem.components.ActionRow
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppCheckbox
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppIcon
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.LocalCloseDialog
import app.notesmcp.android.ui.designsystem.components.SegmentedControl
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import kotlinx.coroutines.launch

/** What the chat list needs from the screen around it. */
internal class ChatListActions(
    val onOpen: (String) -> Unit,
    val onNewChat: () -> Unit,
    val onRetry: () -> Unit,
    val onToggleOlder: () -> Unit,
    val onToggleArchived: () -> Unit = {},
    val onRestore: (Chat) -> Unit = {},
    val held: HeldActions? = null,
    val onOpenHit: (ChatSearchHit) -> Unit = {}
)

/** Which folded groups of the chat list are open. */
internal data class ChatFolds(val older: Boolean = false, val archived: Boolean = false)

/** The chats with agents, first on the Agents screen: recent ones, then the older and the archived ones folded. */
internal fun LazyListScope.chatList(
    state: ResourceState<ChatList>,
    folds: ChatFolds,
    actions: ChatListActions,
    search: ChatSearchState? = null
) {
    if (state is ResourceState.Content && !state.value.allowed) return
    item(key = "chats-title") { ChatsHeader(actions.onNewChat) }
    when (state) {
        ResourceState.Loading -> item(key = "chats-loading") { LoadingRows(rows = LOADING_CHATS) }
        is ResourceState.Error -> item(key = "chats-error") { ErrorState(state.error, actions.onRetry) }
        is ResourceState.Content -> {
            val list = state.value
            val any = list.recent.isNotEmpty() || list.older.isNotEmpty() || list.archived.isNotEmpty()
            if (search != null && any) item(key = "chats-search") { ChatSearchField(search) }
            if (search?.active == true) chatSearchResults(search, actions.onOpenHit) else chatRows(list, folds, actions)
        }
    }
}

/** The approvals queue, recent chats, then the older and the archived ones folded. */
private fun LazyListScope.chatRows(list: ChatList, folds: ChatFolds, actions: ChatListActions) {
    actions.held?.let { heldQueue(list.held, it) }
    items(list.recent.size, key = { "chat:${list.recent[it].id}" }, contentType = { "chat" }) { index ->
        ChatRow(list.recent[index]) { actions.onOpen(list.recent[index].id) }
    }
    if (list.older.isNotEmpty()) {
        item(key = "chats-older") {
            FoldToggle(R.string.agents_chats_older, list.older.size, folds.older, actions.onToggleOlder)
        }
    }
    if (folds.older) {
        items(list.older.size, key = { "chat:${list.older[it].id}" }, contentType = { "chat" }) { index ->
            ChatRow(list.older[index]) { actions.onOpen(list.older[index].id) }
        }
    }
    archivedChats(list.archived, folds.archived, actions)
}

@Composable
private fun ChatsHeader(onNewChat: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().padding(start = Spacing.lg, end = Spacing.sm, top = Spacing.lg),
        verticalAlignment = Alignment.CenterVertically
    ) {
        AppText(
            stringResource(R.string.agents_chats),
            modifier = Modifier.weight(1f).semantics { heading() },
            style = AppTheme.type.sectionTitle
        )
        AppButton(
            stringResource(R.string.agents_chat_new),
            onNewChat,
            style = ButtonStyle.QUIET,
            iconRes = R.drawable.ic_plus
        )
    }
}

/**
 * Name, the last message, each agent with its mark and state in words, its time, and what waits for approval.
 * TalkBack hears the row as one sentence in that order, not as loose bits.
 */
@Composable
private fun ChatRow(chat: Chat, onOpen: () -> Unit) {
    val spoken = chatSentence(chat)
    Row(
        Modifier.fillMaxWidth()
            .heightIn(min = Sizes.listRow)
            .clickable(onClick = onOpen)
            // One sentence for TalkBack, as ListRow does; the words stay in the tree for search and tests.
            .semantics(mergeDescendants = true) {
                contentDescription = spoken
                role = Role.Button
            }
            .padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        horizontalArrangement = Arrangement.spacedBy(Spacing.md),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(Spacing.xxs)) {
            Row(
                horizontalArrangement = Arrangement.spacedBy(Spacing.xs),
                verticalAlignment = Alignment.CenterVertically
            ) {
                // Unread is a heavier title and a dot, never a count: count badges mean "needs you".
                if (chat.unread) {
                    Box(Modifier.size(Spacing.sm).background(AppTheme.colors.accent, CircleShape))
                }
                AppText(
                    chat.title,
                    Modifier.weight(1f, fill = false),
                    style = if (chat.unread) unreadTitle() else AppTheme.type.bodyStrong,
                    maxLines = 1
                )
                if (chat.paused) RowDetail("· " + stringResource(R.string.agents_chat_paused_word))
            }
            RowDetail(previewText(chat), maxLines = 1)
            AgentStates(chat)
            // The whole folder they work in, in words: a phone has no tooltip.
            chatFolders(chat.members).takeIf { it.isNotEmpty() }?.let { RowDetail(it) }
        }
        Column(horizontalAlignment = Alignment.End, verticalArrangement = Arrangement.spacedBy(Spacing.xxs)) {
            chat.lastActivityAt?.let { RowDetail(postTime(it)) }
            if (chat.asking != null) {
                NeedsYouBadge(stringResource(R.string.agents_chat_asks_you))
            } else if (chat.waiting > 0) {
                WaitingBadge(chat.waiting)
            }
        }
    }
}

/** Each agent NotesMCP runs, with its mark and "Planner · Answering a message"; an outside agent says so. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun AgentStates(chat: Chat) {
    val run = runAgents(chat)
    if (run.isEmpty()) {
        if (chat.kind == ChatKind.DIRECT) RowDetail(stringResource(R.string.agents_chat_outside))
        return
    }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(Spacing.sm)) {
        run.take(STATES_SHOWN).forEach { (member, state) ->
            Row(
                horizontalArrangement = Arrangement.spacedBy(Spacing.xs),
                verticalAlignment = Alignment.CenterVertically
            ) {
                AgentStateMark(state)
                RowDetail(agentWord(member), maxLines = 1)
            }
        }
        if (run.size > STATES_SHOWN) RowDetail("+${run.size - STATES_SHOWN}")
    }
}

private fun runAgents(chat: Chat): List<Pair<ChatMember, AgentState>> =
    chat.members.mapNotNull { member -> member.state?.let { member to it } }

@Composable
private fun agentWord(member: ChatMember): String = listOfNotNull(member.name, memberState(member)).joinToString(" · ")

/** The row read aloud: "launch. Unread. Planner: Done. Planner · Answering a message. 2 to approve. 10:42". */
@Composable
private fun chatSentence(chat: Chat): String {
    val agents = runAgents(chat).map { agentWord(it.first) }
    val outside = stringResource(R.string.agents_chat_outside)
        .takeIf { agents.isEmpty() && chat.kind == ChatKind.DIRECT }
    return listOfNotNull(
        chat.title,
        stringResource(R.string.agents_chat_unread).takeIf { chat.unread },
        stringResource(R.string.agents_chat_paused_word).takeIf { chat.paused },
        previewText(chat).ifBlank { null },
        agents.joinToString(", ").ifBlank { null } ?: outside,
        stringResource(R.string.agents_chat_asks_you).takeIf { chat.asking != null },
        stringResource(R.string.agents_chat_to_approve, chat.waiting)
            .takeIf { chat.waiting > 0 && chat.asking == null },
        chat.lastActivityAt?.let { postTime(it) }
    ).joinToString(". ")
}

private const val STATES_SHOWN = 3
private const val LOADING_CHATS = 3

/**
 * "You: …", "Planner: …" in a group, the text alone in a direct chat; "No messages yet" for a new direct chat.
 * What a member waits for stands in for the last message while it lasts, as the web list does.
 */
@Composable
private fun previewText(chat: Chat): String {
    // A tool call waiting for your answer comes first: the agent stands still until you answer.
    chat.asking?.let { return stringResource(R.string.agents_chat_asks_row, it.author, it.label) }
    chat.waitingMember?.let { member ->
        val waiting = member.waitingFor.orEmpty()
        return if (chat.kind == ChatKind.DIRECT) {
            waiting
        } else {
            stringResource(R.string.agents_chat_someone_said, member.name, waiting)
        }
    }
    val text = chat.preview?.let(::preview) ?: return if (chat.kind == ChatKind.DIRECT) {
        stringResource(R.string.agents_chat_no_messages)
    } else {
        ""
    }
    val author = chat.previewAuthor
    return when {
        author == YOU -> stringResource(R.string.agents_chat_you_said, text)
        author != null && chat.kind != ChatKind.DIRECT ->
            stringResource(R.string.agents_chat_someone_said, author, text)
        else -> text
    }
}

private const val HALF_TURN = 180f

/** The server names the person "You" in previews and posts. */
internal const val YOU = "You"

@Composable
internal fun WaitingBadge(count: Int) = NeedsYouBadge(stringResource(R.string.agents_chat_to_approve, count))

@Composable
private fun NeedsYouBadge(text: String) {
    AppText(
        text,
        Modifier.background(AppTheme.colors.waitSoft, Radii.full)
            .padding(horizontal = Spacing.sm, vertical = Spacing.xxs),
        style = AppTheme.type.captionLabel,
        color = AppTheme.colors.ink
    )
}

/** Archived chats under their own fold, each with Restore, as on the web. */
private fun LazyListScope.archivedChats(archived: List<Chat>, open: Boolean, actions: ChatListActions) {
    if (archived.isEmpty()) return
    item(key = "chats-archived") {
        FoldToggle(R.string.agents_chats_archived, archived.size, open, actions.onToggleArchived)
    }
    if (!open) return
    items(archived.size, key = { "archived:${archived[it].id}" }, contentType = { "archived" }) { index ->
        ArchivedRow(archived[index]) { actions.onRestore(archived[index]) }
    }
}

@Composable
private fun ArchivedRow(chat: Chat, onRestore: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().heightIn(min = Sizes.touchTarget).padding(start = Spacing.lg, end = Spacing.sm),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalAlignment = Alignment.CenterVertically
    ) {
        AppText(chat.title, Modifier.weight(1f), style = AppTheme.type.body, maxLines = 1)
        val named = stringResource(R.string.agents_chat_restore_named, chat.title)
        AppButton(
            stringResource(R.string.action_restore),
            onRestore,
            Modifier.semantics { contentDescription = named },
            style = ButtonStyle.QUIET
        )
    }
}

@Composable
private fun FoldToggle(label: Int, count: Int, open: Boolean, onToggle: () -> Unit) {
    Row(
        Modifier.fillMaxWidth()
            .heightIn(min = Sizes.touchTarget)
            .clickable(onClick = onToggle)
            .padding(horizontal = Spacing.lg),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalAlignment = Alignment.CenterVertically
    ) {
        AppText(
            "${stringResource(label)} ($count)",
            style = AppTheme.type.secondary,
            color = AppTheme.colors.ink2
        )
        AppIcon(
            R.drawable.ic_chevron_down,
            Modifier.graphicsLayer { rotationZ = if (open) HALF_TURN else 0f },
            tint = AppTheme.colors.ink3
        )
    }
}

/**
 * New chat: a name, the agents in it and how their messages to each other go. [create] answers the new chat, which
 * then opens; a refusal stays in the dialog so nothing typed is lost.
 */
@Composable
internal fun NewChatDialog(
    agents: List<ChatMember>,
    create: suspend (String, List<String>, ChatMode) -> AppResult<Chat>,
    onCreated: (Chat) -> Unit,
    onDismiss: () -> Unit
) {
    var name by rememberSaveable { mutableStateOf("") }
    val picked = remember { mutableStateListOf<String>() }
    var mode by rememberSaveable { mutableStateOf(ChatMode.APPROVE) }
    var problem by remember { mutableStateOf<String?>(null) }
    var error by remember { mutableStateOf<AppError?>(null) }
    var saving by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val pickOne = stringResource(R.string.agents_new_chat_pick)
    AppDialog(stringResource(R.string.agents_chat_new), onDismiss) {
        RowDetail(stringResource(R.string.agents_new_chat_note))
        AppTextField(
            name,
            { name = it },
            label = stringResource(R.string.agents_new_chat_name),
            placeholder = stringResource(R.string.agents_new_chat_name_hint)
        )
        AppText(stringResource(R.string.agents_new_chat_agents), style = AppTheme.type.captionLabel)
        if (agents.isEmpty()) RowDetail(stringResource(R.string.agents_new_chat_none))
        agents.forEach { agent ->
            AppCheckbox(
                checked = agent.prefix in picked,
                onCheckedChange = { on -> if (on) picked += agent.prefix else picked -= agent.prefix },
                label = agent.name
            )
        }
        problem?.let { AppText(it, color = AppTheme.colors.signal, style = AppTheme.type.secondary) }
        AppText(stringResource(R.string.agents_mode_title), style = AppTheme.type.captionLabel)
        ModeChoice(mode) { mode = it }
        error?.let { AppText(it.message(), color = AppTheme.colors.signal, style = AppTheme.type.secondary) }
        val close = LocalCloseDialog.current ?: onDismiss
        ActionRow {
            AppButton(stringResource(R.string.action_cancel), close, style = ButtonStyle.QUIET)
            AppButton(
                stringResource(R.string.agents_new_chat_create),
                onClick = {
                    problem = pickOne.takeIf { picked.isEmpty() }
                    if (problem == null && name.isNotBlank() && !saving) {
                        saving = true
                        scope.launch {
                            when (val result = create(name.trim(), picked.toList(), mode)) {
                                is AppResult.Success -> onCreated(result.value)
                                is AppResult.Failure -> error = result.error
                            }
                            saving = false
                        }
                    }
                },
                style = ButtonStyle.PRIMARY,
                enabled = name.isNotBlank(),
                loading = saving
            )
        }
    }
}

/** Approve each or Auto, with what the choice means under it. */
@Composable
internal fun ModeChoice(mode: ChatMode, onPick: (ChatMode) -> Unit) {
    SegmentedControl(
        options = listOf(
            ChatMode.APPROVE.name to stringResource(R.string.agents_mode_approve),
            ChatMode.AUTO.name to stringResource(R.string.agents_mode_auto)
        ),
        selectedKey = mode.name,
        onSelect = { onPick(ChatMode.valueOf(it)) }
    )
    RowDetail(
        stringResource(if (mode == ChatMode.AUTO) R.string.agents_mode_auto_note else R.string.agents_mode_approve_note)
    )
}

@Composable
private fun unreadTitle() = AppTheme.type.bodyStrong.copy(fontWeight = FontWeight.SemiBold)
