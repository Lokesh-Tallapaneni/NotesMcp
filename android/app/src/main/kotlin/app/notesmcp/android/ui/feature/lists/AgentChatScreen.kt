package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.Saver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.edit.CatalogAction
import app.notesmcp.android.domain.format.chipColours
import app.notesmcp.android.domain.format.folderName
import app.notesmcp.android.domain.format.folderPaths
import app.notesmcp.android.domain.model.AgentMainAction
import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatKind
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.domain.model.ChatPost
import app.notesmcp.android.domain.quickadd.AddedItem
import app.notesmcp.android.ui.common.ChoiceButton
import app.notesmcp.android.ui.common.ErrorState
import app.notesmcp.android.ui.common.HeaderIconButton
import app.notesmcp.android.ui.common.LoadingRows
import app.notesmcp.android.ui.common.PageHeader
import app.notesmcp.android.ui.common.SheetTitle
import app.notesmcp.android.ui.common.WhileVisible
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppDialog
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.AppTextField
import app.notesmcp.android.ui.designsystem.components.BottomSheet
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.Chip
import app.notesmcp.android.ui.designsystem.components.LocalCloseDialog
import app.notesmcp.android.ui.designsystem.components.StatusChip
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage
import app.notesmcp.android.ui.designsystem.components.listBottomPadding
import app.notesmcp.android.ui.designsystem.components.rememberCopyText
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.designsystem.tokens.agentChip
import app.notesmcp.android.ui.feature.projects.CatalogActionsViewModel
import app.notesmcp.android.ui.feature.projects.CatalogEvent
import app.notesmcp.android.ui.feature.projects.CatalogNotice
import app.notesmcp.android.ui.feature.projects.CatalogToast
import java.io.File
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.launch

@Composable
fun AgentChatRoute(
    viewModel: AgentChatViewModel,
    catalog: CatalogActionsViewModel,
    onBack: () -> Unit,
    modifier: Modifier = Modifier,
    onAdded: (AddedItem) -> Unit = {},
    links: RunLinks,
    focusPost: String? = null,
    exportChat: (suspend (Chat) -> AppResult<File>)? = null
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    LaunchedEffect(state.saved) {
        val saved = state.saved ?: return@LaunchedEffect
        onAdded(saved)
        viewModel.onEvent(ChatEvent.SavedShown)
    }
    LaunchedEffect(state.newRun) {
        val run = state.newRun ?: return@LaunchedEffect
        viewModel.onEvent(ChatEvent.RunOpened)
        // One ongoing chat: the new run is in this conversation, which is read again already.
        if (run.chatId != viewModel.state.value.chat?.id) links.onRun(run)
    }
    val catalogState by catalog.state.collectAsStateWithLifecycle()
    // Read again whenever the screen comes back; the live stream keeps it current while it is shown.
    WhileVisible(viewModel) {
        viewModel.onEvent(ChatEvent.Refresh)
        viewModel.onEvent(ChatEvent.Shown(true))
        try {
            awaitCancellation()
        } finally {
            viewModel.onEvent(ChatEvent.Shown(false))
        }
    }
    LaunchedEffect(state.closed) { if (state.closed) onBack() }
    // A toast already showing when the chat opened (say, the Undo of its own archive) never closes it.
    val noticeOnArrival = remember { catalogState.notice?.id }
    LaunchedEffect(catalogState.notice) {
        val chatId = state.chat?.id ?: return@LaunchedEffect
        if (archivedHere(catalogState.notice, chatId, noticeOnArrival)) viewModel.onEvent(ChatEvent.Archived)
    }
    val share = exportChat?.let { rememberChatShare(it) { viewModel.onEvent(ChatEvent.ShareFailed) } }
    val agentActions = AgentActions(catalogState.adminAvailable, catalog::onEvent, share)
    Box(modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        AgentChatScreen(state, viewModel::onEvent, agentActions, onBack, links, focusPost)
        ChatToast(state, viewModel::onEvent, Modifier.align(Alignment.BottomCenter))
        CatalogToast(catalogState.notice, catalog::onEvent, Modifier.align(Alignment.BottomCenter))
    }
}

/**
 * Start, stop and restart the agents of a chat, through the same admin actions as before; [share] hands the
 * chat as Markdown to another app (null where the screen cannot).
 */
internal class AgentActions(
    val allowed: Boolean,
    val onCatalog: (CatalogEvent) -> Unit,
    val share: ((Chat) -> Unit)? = null
) {
    fun run(agentId: String, name: String, action: AgentMainAction) =
        onCatalog(CatalogEvent.Run(CatalogAction.RunAgent(agentId, name, action)))

    /** Asks to archive [chat]; the chat closes once the server has done it ([archivedHere]), never before. */
    fun archive(chat: Chat) {
        if (!allowed) {
            onCatalog(CatalogEvent.TappedAdminOnly)
            return
        }
        onCatalog(CatalogEvent.Run(CatalogAction.ArchiveChat(chat.id, chat.title)))
    }
}

/**
 * True when [notice] says the server archived [chatId]: only then does the open chat close. A failure keeps it open
 * beside the error toast, and a notice older than the screen ([seenOnArrival]) is ignored.
 */
internal fun archivedHere(notice: CatalogNotice?, chatId: String, seenOnArrival: Long?): Boolean =
    notice is CatalogNotice.Done &&
        notice.id != seenOnArrival &&
        (notice.action as? CatalogAction.ArchiveChat)?.chatId == chatId

/** What is open over the chat: a sheet or a dialog. */
private sealed interface ChatOverlay {
    /** The name it is kept under across rotation. */
    val saveTag: String

    data object Mode : ChatOverlay {
        override val saveTag get() = "mode"
    }

    data object More : ChatOverlay {
        override val saveTag get() = "more"
    }

    data object Rename : ChatOverlay {
        override val saveTag get() = "rename"
    }

    /** An overlay about one post, kept across rotation by the post's id. */
    sealed interface OnPost : ChatOverlay {
        val post: ChatPost
    }

    data class EditHeld(override val post: ChatPost) : OnPost {
        override val saveTag get() = "held"
    }

    data class Decline(override val post: ChatPost) : OnPost {
        override val saveTag get() = "decline"
    }

    data class EditQueued(override val post: ChatPost) : OnPost {
        override val saveTag get() = "queued"
    }

    /** What a long press on a post offers: Reply, and for an agent's answer, keeping it as a note or task. */
    data class PostMenu(override val post: ChatPost) : OnPost {
        override val saveTag get() = "menu"
    }
}

private val PLAIN_OVERLAYS = listOf(ChatOverlay.Mode, ChatOverlay.More, ChatOverlay.Rename).associateBy { it.saveTag }
private val POST_OVERLAYS: Map<String, (ChatPost) -> ChatOverlay> = mapOf(
    "held" to ChatOverlay::EditHeld,
    "decline" to ChatOverlay::Decline,
    "queued" to ChatOverlay::EditQueued,
    "menu" to ChatOverlay::PostMenu
)

/** Keeps the open sheet across rotation: its kind and post id, the post found again in the chat on return. */
private fun overlaySaver(postOf: (String) -> ChatPost?) = Saver<ChatOverlay?, List<String>>(
    save = { overlay -> overlay?.let { listOfNotNull(it.saveTag, (it as? ChatOverlay.OnPost)?.post?.id) } },
    restore = { saved ->
        val tag = saved.first()
        PLAIN_OVERLAYS[tag] ?: saved.getOrNull(1)?.let(postOf)?.let { post -> POST_OVERLAYS[tag]?.invoke(post) }
    }
)

@Composable
internal fun AgentChatScreen(
    state: AgentChatState,
    onEvent: (ChatEvent) -> Unit,
    agents: AgentActions,
    onBack: () -> Unit,
    links: RunLinks,
    focusPost: String? = null
) {
    var overlay by rememberSaveable(stateSaver = overlaySaver(state::postOf)) { mutableStateOf<ChatOverlay?>(null) }
    val chat = state.chat
    Column(Modifier.widthIn(max = Sizes.contentMaxWidth).fillMaxSize().imePadding()) {
        ChatHeader(state, onBack) { overlay = it }
        chat?.let { ChatAutomationLink(it, links) }
        chat?.takeIf { it.kind != ChatKind.DIRECT }?.let { MemberChips(it) { overlay = ChatOverlay.Mode } }
        when {
            chat == null && state.loadError != null -> ErrorState(state.loadError, { onEvent(ChatEvent.Refresh) })
            chat == null -> LoadingRows()
            else -> {
                if (chat.paused) PausedNote(chat.pausedByYou, onEvent)
                Messages(state, chat, onEvent, agents, links, Modifier.weight(1f), focusPost) { overlay = it }
                AnsweringRow(state, chat, onEvent)
                QueuedStrip(state, onEvent) { overlay = ChatOverlay.EditQueued(it) }
                ChatComposer(state, onEvent)
            }
        }
    }
    chat?.let { Overlays(overlay, it, onEvent, agents) { next -> overlay = next } }
    state.askSendWaiting?.let { SendWaitingDialog(it, onEvent) }
}

/** Switching to Auto with messages waiting: send them too, or keep them; closing the dialog keeps the mode. */
@Composable
private fun SendWaitingDialog(waiting: Int, onEvent: (ChatEvent) -> Unit) {
    AppDialog(pluralStringResource(R.plurals.agents_mode_ask, waiting, waiting), { onEvent(ChatEvent.CancelMode) }) {
        AppText(stringResource(R.string.agents_mode_auto_note), color = AppTheme.colors.ink2)
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Spacing.sm, Alignment.End)) {
            AppButton(
                stringResource(R.string.agents_mode_keep),
                { onEvent(ChatEvent.ConfirmMode(sendWaiting = false)) },
                style = ButtonStyle.QUIET
            )
            AppButton(
                stringResource(R.string.agents_mode_send_them),
                { onEvent(ChatEvent.ConfirmMode(sendWaiting = true)) },
                style = ButtonStyle.PRIMARY
            )
        }
    }
}

/**
 * Back, the name (with a direct chat's agent state under it) and ⋯, nothing else, so a long name keeps one line on a
 * 360 dp phone. The mode is a chip on the members line; a direct agent's Start or Stop is the first choice in ⋯.
 */
@Composable
private fun ChatHeader(state: AgentChatState, onBack: () -> Unit, open: (ChatOverlay) -> Unit) {
    val chat = state.chat
    PageHeader(
        title = chat?.title.orEmpty(),
        onBack = onBack,
        subtitle = chat?.takeIf { it.kind == ChatKind.DIRECT }?.let { membersLine(it) },
        end = chat?.takeIf(::hasMore)?.let {
            {
                val more = stringResource(R.string.agents_chat_more, it.title)
                HeaderIconButton(R.drawable.ic_more, more, { open(ChatOverlay.More) })
            }
        }
    )
}

private fun hasMore(chat: Chat): Boolean =
    chat.kind != ChatKind.DIRECT || chat.members.singleOrNull()?.agentId != null

/** "Running" or "Answering a message" for the chat's one agent, or "Runs outside this server". */
@Composable
private fun membersLine(chat: Chat): String {
    val one = chat.members.singleOrNull()
    return when {
        one == null -> chat.members.joinToString(" · ") { it.name }
        one.agentId == null ->
            listOfNotNull(one.job, one.stateText ?: stringResource(R.string.agents_chat_outside)).joinToString(" · ")
        else ->
            listOf(one.job.orEmpty(), memberState(one).orEmpty(), folderName(one.workdir))
                .filter { it.isNotEmpty() }
                .joinToString(" · ")
    }
}

/**
 * A group's members as chips in their colours, each with its state as a mark and in words, so a glance says who
 * is in the chat and whether each one runs. One line that scrolls sideways, like the web's header chips.
 */
@Composable
private fun MemberChips(chat: Chat, onMode: () -> Unit) {
    val colours = chipColours(chat.members.map { it.prefix })
    val outside = stringResource(R.string.agents_chat_outside)
    Row(
        Modifier.fillMaxWidth().horizontalScroll(
            rememberScrollState()
        ).padding(horizontal = Spacing.lg, vertical = Spacing.xs),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalAlignment = Alignment.CenterVertically
    ) {
        // Approve each or Auto leads the line and opens the same choice the header used to hold.
        Chip(stringResource(chat.mode.label()), onClick = onMode, trailing = "▾")
        chat.members.forEach { member ->
            val (text, background) = AppTheme.colors.agentChip(colours.getValue(member.prefix))
            Row(
                Modifier.background(
                    background,
                    Radii.control
                ).padding(end = Spacing.sm).semantics(mergeDescendants = true) {
                },
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(Spacing.xs)
            ) {
                AgentStateMark(member.state ?: AgentState.UNKNOWN)
                AppText(member.name, style = AppTheme.type.captionLabel, color = text, maxLines = 1)
                member.job?.let {
                    AppText(
                        it,
                        Modifier.widthIn(max = Sizes.tableCellMax),
                        style = AppTheme.type.caption,
                        color = AppTheme.colors.ink2,
                        maxLines = 1
                    )
                }
                folderName(member.workdir).takeIf { it.isNotEmpty() }?.let {
                    AppText(it, style = AppTheme.type.caption, color = AppTheme.colors.ink3, maxLines = 1)
                }
                AppText(
                    memberState(member) ?: outside,
                    style = AppTheme.type.caption,
                    color = AppTheme.colors.ink2,
                    maxLines = 1
                )
            }
        }
    }
}

private fun ChatMode.label(): Int =
    if (this == ChatMode.AUTO) R.string.agents_mode_auto else R.string.agents_mode_approve

private fun ChatMode.note(): Int =
    if (this == ChatMode.AUTO) R.string.agents_mode_auto_note else R.string.agents_mode_approve_note

@Composable
private fun PausedNote(byYou: Boolean, onEvent: (ChatEvent) -> Unit) {
    Row(
        Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.xs),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalAlignment = Alignment.CenterVertically
    ) {
        val note = if (byYou) R.string.agents_chat_paused_by_you_note else R.string.agents_chat_paused_note
        StatusChip(stringResource(note), Modifier.weight(1f))
        AppButton(stringResource(R.string.agents_resume), { onEvent(ChatEvent.Resume) }, style = ButtonStyle.PRIMARY)
    }
}

/**
 * The posts oldest first, then the answers being written. While you read the newest it follows them; scrolled
 * up, nothing moves and a pill counts what arrived.
 */
@Composable
private fun Messages(
    state: AgentChatState,
    chat: Chat,
    onEvent: (ChatEvent) -> Unit,
    agents: AgentActions,
    links: RunLinks,
    modifier: Modifier,
    focusPost: String?,
    open: (ChatOverlay) -> Unit
) {
    val list = rememberLazyListState()
    val scope = rememberCoroutineScope()
    val posts = state.posts
    val answers = state.answers.values.toList()
    val earlierRow = if (state.hasEarlier) 1 else 0
    val count = earlierRow + posts.size + answers.size
    val follow = rememberFollow(list, posts.size, count, answers.sumOf { it.text.length + it.steps.size })
    val flashing = focusedPost(focusPost, state, list, follow, onEvent)
    val actions = PostActions(
        onEvent = onEvent,
        onEdit = { open(ChatOverlay.EditHeld(it)) },
        onDecline = { open(ChatOverlay.Decline(it)) },
        onMore = { open(ChatOverlay.PostMenu(it)) },
        onJump = { id ->
            val index = posts.indexOfFirst { it.id == id }
            if (index >= 0) scope.launch { list.animateScrollToItem(earlierRow + index) }
        },
        quoteOf = state::postOf
    )
    Box(modifier.fillMaxWidth()) {
        val pinned by remember(list) { derivedStateOf { answerAboveTop(list) } }
        if (posts.isEmpty() && answers.isEmpty()) {
            EmptyChat()
        } else {
            LazyColumn(
                Modifier.fillMaxSize(),
                state = list,
                contentPadding = PaddingValues(Spacing.lg, Spacing.lg, Spacing.lg, listBottomPadding()),
                verticalArrangement = Arrangement.spacedBy(Spacing.md)
            ) {
                if (state.hasEarlier) {
                    item(key = "earlier") {
                        AppButton(
                            stringResource(R.string.agents_chat_earlier),
                            { onEvent(ChatEvent.LoadEarlier) },
                            style = ButtonStyle.QUIET,
                            loading = state.loadingEarlier
                        )
                    }
                }
                items(posts.size, key = { "post:${posts[it].id}" }, contentType = { "post" }) { index ->
                    FoundTint(posts[index].id == flashing) { ChatPostRow(index, chat, state, actions, links) }
                }
                items(answers.size, key = { answerKey(answers[it].agentId) }, contentType = { "answer" }) { index ->
                    val answer = answers[index]
                    AnswerInProgress(
                        agentName(chat, answer),
                        agentColour(chat, answer),
                        answer,
                        stopFor(answer, chat, agents),
                        pinned = pinned == answer.agentId,
                        answered = answer.asking?.id?.let { it in state.asksAnswered } == true,
                        onAnswer = { ask, allow -> onEvent(ChatEvent.AnswerAsk(ask, allow)) }
                    )
                }
            }
        }
        answers.firstOrNull { it.agentId == pinned }?.let { answer ->
            PinnedAnswerHeadline(
                agentName(chat, answer),
                agentColour(chat, answer),
                answer,
                stopFor(answer, chat, agents),
                Modifier.align(Alignment.TopCenter).padding(top = Spacing.xs)
            )
        }
        if (follow.unseen > 0) {
            NewMessagesPill(follow.unseen, Modifier.align(Alignment.BottomCenter)) {
                scope.launch { follow.jumpToEnd(list, count) }
            }
        }
    }
}

private fun answerKey(agentId: String) = "answer:$agentId"

private fun agentName(chat: Chat, answer: LiveAnswer): String =
    chat.members.firstOrNull { it.agentId == answer.agentId }?.name.orEmpty()

private fun agentColour(chat: Chat, answer: LiveAnswer): Int? =
    chat.members.firstOrNull {
        it.agentId == answer.agentId
    }?.let { chipColours(chat.members.map { m -> m.prefix })[it.prefix] }

private fun stopFor(answer: LiveAnswer, chat: Chat, agents: AgentActions): (() -> Unit)? = {
    agents.run(answer.agentId, agentName(chat, answer), AgentMainAction.STOP_ANSWER)
}.takeIf { agents.allowed }

/** The agent whose answer is on screen with its own headline scrolled above the top, if any. */
private fun answerAboveTop(list: LazyListState): String? {
    val info = list.layoutInfo
    return info.visibleItemsInfo.firstOrNull { item ->
        (item.key as? String)?.startsWith(answerKey("")) == true && item.offset < info.viewportStartOffset
    }?.let { (it.key as String).removePrefix(answerKey("")) }
}

/** Whether the list follows the newest message, and how many arrived while it did not. */
@Stable
internal class ChatFollow {
    var following by mutableStateOf(true)
    var unseen by mutableIntStateOf(0)

    /** The end of the newest message, not its top: a long answer would otherwise leave the rest below. */
    suspend fun jumpToEnd(list: LazyListState, count: Int) {
        list.animateScrollToItem(count - 1)
        list.scrollToItem(count - 1, Int.MAX_VALUE)
        following = true
        unseen = 0
    }
}

/**
 * Keeps the newest in view while you are at the end (a new post, a growing answer); scrolled up, it leaves the list
 * where it is and counts the new posts instead.
 */
@Composable
private fun rememberFollow(list: LazyListState, posts: Int, count: Int, growth: Int): ChatFollow {
    val follow = remember { ChatFollow() }
    var seenPosts by remember { mutableIntStateOf(posts) }
    LaunchedEffect(list) {
        snapshotFlow { list.isScrollInProgress to list.canScrollForward }.collect { (moving, more) ->
            if (moving) follow.following = !more
            if (!more) follow.unseen = 0
        }
    }
    LaunchedEffect(count, growth) {
        if (count == 0) return@LaunchedEffect
        if (follow.following) {
            list.scrollToItem(count - 1, Int.MAX_VALUE)
        } else if (posts > seenPosts) {
            follow.unseen += posts - seenPosts
        }
        seenPosts = posts
    }
    return follow
}

/** The drawn pill stays small; the tap target around it is the full 48 dp. */
@Composable
private fun NewMessagesPill(count: Int, modifier: Modifier, onClick: () -> Unit) {
    Box(
        modifier.clickable(onClick = onClick).heightIn(min = Sizes.touchTarget).padding(horizontal = Spacing.sm),
        contentAlignment = Alignment.Center
    ) {
        AppText(
            pluralStringResource(R.plurals.agents_chat_new_messages, count, count),
            Modifier.background(AppTheme.colors.ink, Radii.full)
                .padding(horizontal = Spacing.md, vertical = Spacing.sm),
            color = AppTheme.colors.onInk,
            style = AppTheme.type.captionLabel
        )
    }
}

@Composable
private fun EmptyChat() {
    Column(
        Modifier.fillMaxWidth().padding(Spacing.lg),
        verticalArrangement = Arrangement.spacedBy(Spacing.xs)
    ) {
        AppText(stringResource(R.string.agents_chat_no_messages), style = AppTheme.type.bodyStrong)
        RowDetail(stringResource(R.string.agents_chat_empty_note))
    }
}

@Composable
private fun Overlays(
    overlay: ChatOverlay?,
    chat: Chat,
    onEvent: (ChatEvent) -> Unit,
    agents: AgentActions,
    show: (ChatOverlay?) -> Unit
) {
    val close = { show(null) }
    BottomSheet(visible = overlay == ChatOverlay.Mode, onDismiss = close) {
        SheetTitle(stringResource(R.string.agents_mode_title))
        ChatMode.entries.forEach { mode ->
            ChoiceButton(stringResource(mode.label()), selected = chat.mode == mode) {
                close()
                onEvent(ChatEvent.SetMode(mode))
            }
        }
        RowDetail(stringResource(chat.mode.note()))
    }
    BottomSheet(visible = overlay == ChatOverlay.More, onDismiss = close) {
        SheetTitle(chat.title)
        FolderPaths(chat)
        MoreChoices(chat, agents, onEvent, show)
    }
    val menuPost = (overlay as? ChatOverlay.PostMenu)?.post
    BottomSheet(visible = menuPost != null, onDismiss = close) {
        if (menuPost != null) PostMenuChoices(menuPost, onEvent, close)
    }
    val save = stringResource(R.string.action_save)
    when (overlay) {
        is ChatOverlay.Decline -> DeclineDialog(
            overlay.post.author,
            overlay.post.recipients.joinToString(", ") { it.name },
            enabled = true,
            onDismiss = close
        ) { onEvent(ChatEvent.Decline(overlay.post, it)) }
        ChatOverlay.Rename -> TextDialog(
            TextEdit(stringResource(R.string.agents_chat_rename_title, chat.title), chat.title, save),
            close
        ) { onEvent(ChatEvent.Rename(it)) }
        is ChatOverlay.EditHeld -> TextDialog(
            TextEdit(
                stringResource(R.string.agents_chat_edit_title),
                overlay.post.body,
                stringResource(R.string.agents_chat_send)
            ),
            close
        ) { onEvent(ChatEvent.SendEdited(overlay.post, it)) }
        is ChatOverlay.EditQueued -> TextDialog(
            TextEdit(stringResource(R.string.agents_chat_queued_edit_title), overlay.post.body, save),
            close
        ) { onEvent(ChatEvent.EditQueued(overlay.post, it)) }
        else -> Unit
    }
}

/** Where the chat's agents work, in full with Copy, as the web's folder button does. */
@Composable
private fun FolderPaths(chat: Chat) {
    val copy = rememberCopyText()
    val named = chat.kind != ChatKind.DIRECT
    folderPaths(chat.members).forEach { (name, path) ->
        val said = stringResource(R.string.code_copied, path)
        val label = stringResource(R.string.agents_chat_copy_folder, path)
        Row(
            Modifier.fillMaxWidth().padding(horizontal = Spacing.lg),
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column(Modifier.weight(1f)) {
                if (named) RowDetail(name)
                AppText(path, style = AppTheme.type.caption)
            }
            AppButton(
                stringResource(R.string.action_copy),
                { copy(path, said) },
                Modifier.semantics { contentDescription = label },
                style = ButtonStyle.QUIET
            )
        }
    }
}

@Composable
private fun MoreChoices(chat: Chat, agents: AgentActions, onEvent: (ChatEvent) -> Unit, show: (ChatOverlay?) -> Unit) {
    val close = { show(null) }
    val agent = chat.members.singleOrNull()?.takeIf { chat.kind == ChatKind.DIRECT }
    agent?.agentId?.let { id ->
        // Every agent action is admin-only, so a key that cannot run it is told why instead of being refused.
        moreActionsFor(agent.state).forEach { action ->
            ChoiceButton(stringResource(action.label())) {
                close()
                if (agents.allowed) {
                    agents.run(
                        id,
                        agent.name,
                        action
                    )
                } else {
                    agents.onCatalog(CatalogEvent.TappedAdminOnly)
                }
            }
        }
    }
    // Agents answering each other can be held; a chat with one agent has its Stop instead.
    if (chat.kind != ChatKind.DIRECT && !chat.paused) {
        ChoiceButton(stringResource(R.string.agents_chat_pause)) {
            close()
            onEvent(ChatEvent.Pause)
        }
    }
    if (chat.kind == ChatKind.GROUP) {
        ChoiceButton(stringResource(R.string.agents_chat_rename)) { show(ChatOverlay.Rename) }
    }
    agents.share?.let { share ->
        ChoiceButton(stringResource(R.string.agents_chat_share)) {
            close()
            share(chat)
        }
    }
    // A run stays listed under its automation; only the other conversations are put away.
    if (chat.automation == null) {
        ChoiceButton(stringResource(R.string.agents_chat_archive)) {
            close()
            agents.archive(chat)
        }
    }
}

@Composable
private fun PostMenuChoices(post: ChatPost, onEvent: (ChatEvent) -> Unit, close: () -> Unit) {
    SheetTitle(post.author)
    ChoiceButton(stringResource(R.string.agents_chat_reply)) {
        close()
        onEvent(ChatEvent.ReplyTo(post))
    }
    if (post.isAnswer) {
        ChoiceButton(stringResource(R.string.agents_chat_save_note)) {
            close()
            onEvent(ChatEvent.Save(post, asTask = false))
        }
        ChoiceButton(stringResource(R.string.agents_chat_save_task)) {
            close()
            onEvent(ChatEvent.Save(post, asTask = true))
        }
    }
}

/** What a text dialog shows: its title, the text it starts with and the label of its confirm button. */
private data class TextEdit(val title: String, val initial: String, val confirm: String)

/** A dialog that changes one text: a queued message, an agent's held message, a chat's name. */
@Composable
private fun TextDialog(edit: TextEdit, onDismiss: () -> Unit, onDone: (String) -> Unit) {
    var text by rememberSaveable(edit) { mutableStateOf(edit.initial) }
    AppDialog(edit.title, onDismiss, actions = {
        val close = LocalCloseDialog.current ?: onDismiss
        AppButton(stringResource(R.string.action_cancel), close, style = ButtonStyle.QUIET)
        AppButton(
            edit.confirm,
            {
                onDone(text.trim())
                close()
            },
            style = ButtonStyle.PRIMARY,
            enabled = text.isNotBlank()
        )
    }) {
        AppTextField(text, { text = it }, singleLine = false)
    }
}

/** The chat's toast, worded like the web's: it names the action and the message or the chat. */
@Composable
private fun ChatToast(state: AgentChatState, onEvent: (ChatEvent) -> Unit, modifier: Modifier) {
    val notice = state.notice
    val text = notice?.let { noticeText(it) }
    val undoLabel = stringResource(R.string.action_undo)
    ToastHost(
        notice?.let { ToastMessage(it.id, text.orEmpty(), it.undo, undoLabel.takeIf { _ -> it.undo != null }) },
        { onEvent(ChatEvent.NoticeShown(it)) },
        modifier
    )
}

@Composable
private fun noticeText(notice: ChatNotice): String {
    val w = notice.words
    return when (notice.kind) {
        ChatNotice.Kind.SENT -> stringResource(R.string.agents_toast_sent, w[0], w[1])
        ChatNotice.Kind.NOT_SENT -> stringResource(R.string.agents_toast_not_sent, w[0], w[1])
        ChatNotice.Kind.REMOVED -> stringResource(R.string.agents_toast_removed, w[0])
        ChatNotice.Kind.CHANGED -> stringResource(R.string.agents_toast_changed, w[0])
        ChatNotice.Kind.ALREADY_STARTED -> stringResource(R.string.agents_toast_already_started, w[0])
        ChatNotice.Kind.MODE_AUTO -> stringResource(R.string.agents_toast_auto, w[0])
        ChatNotice.Kind.MODE_APPROVE -> stringResource(R.string.agents_toast_approve, w[0])
        ChatNotice.Kind.RESUMED -> stringResource(R.string.agents_toast_resumed, w[0])
        ChatNotice.Kind.PAUSED -> stringResource(R.string.agents_toast_paused, w[0])
        ChatNotice.Kind.STOPPED_ALL -> stringResource(R.string.agents_toast_stopped_all, w[0])
        ChatNotice.Kind.ALLOWED -> stringResource(R.string.agents_toast_allowed, w[0])
        ChatNotice.Kind.DENIED -> stringResource(R.string.agents_toast_denied, w[0])
        ChatNotice.Kind.SENT_NOW -> stringResource(R.string.agents_toast_sent_now, w[0])
        ChatNotice.Kind.RENAMED -> stringResource(R.string.agents_toast_renamed, w[0])
        ChatNotice.Kind.SHARE_FAILED -> stringResource(R.string.agents_chat_share_failed)
        ChatNotice.Kind.FAILED -> notice.error?.message().orEmpty()
    }
}
