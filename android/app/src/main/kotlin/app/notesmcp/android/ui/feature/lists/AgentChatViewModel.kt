package app.notesmcp.android.ui.feature.lists

import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.repository.AgentChatStore
import app.notesmcp.android.domain.format.AgentTags
import app.notesmcp.android.domain.format.Markdown
import app.notesmcp.android.domain.model.AgentRun
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.domain.model.ChatPost
import app.notesmcp.android.domain.model.ChatView
import app.notesmcp.android.domain.model.LiveEvent
import app.notesmcp.android.domain.model.ToolAsk
import app.notesmcp.android.domain.model.TurnProgress
import app.notesmcp.android.domain.model.TurnStep
import app.notesmcp.android.domain.quickadd.AddedItem
import java.time.Instant
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

/**
 * An agent's answer while it is written: what the live stream has added so far, and when this screen first saw it.
 * [part] is the last live event it holds; [waiting] are later ones that came after a gap, kept until the chat is read.
 */
data class LiveAnswer(
    val agentId: String,
    val turnId: String,
    val text: String,
    val thinking: String,
    val steps: List<TurnStep>,
    val moreSteps: Int,
    val since: Instant,
    val part: Int = 0,
    val waiting: List<LiveEvent.AgentProgress> = emptyList(),
    /** Lines of [text] in finished blocks: shown as markdown, the open block after them as growing text. */
    val stableLines: Int = 0,
    /** The tool call waiting for your Allow or Deny. */
    val asking: ToolAsk? = null
) {
    /** This answer with [event] added, or null when events before it are missing. A repeated event changes nothing. */
    fun plus(event: LiveEvent.AgentProgress): LiveAnswer? = when {
        event.part <= part -> this
        event.part != part + 1 -> null
        else -> copy(
            text = text + event.text,
            thinking = thinking + event.thinking,
            steps = mergeSteps(steps, event.steps),
            moreSteps = event.moreSteps,
            part = event.part,
            stableLines = maxOf(stableLines, event.stableLines),
            asking = event.asking
        )
    }
}

/** A toast the chat shows; the screen words it from [kind] and [words] (names and the start of a message). */
data class ChatNotice(
    val id: Long,
    val kind: Kind,
    val words: List<String> = emptyList(),
    val undo: (() -> Unit)? = null,
    val error: AppError? = null
) {
    enum class Kind {
        SENT,
        NOT_SENT,
        REMOVED,
        CHANGED,
        ALREADY_STARTED,
        MODE_AUTO,
        MODE_APPROVE,
        RESUMED,
        PAUSED,
        SENT_NOW,
        STOPPED_ALL,
        ALLOWED,
        DENIED,
        RENAMED,
        SHARE_FAILED,
        FAILED
    }
}

data class AgentChatState(
    val view: ChatView? = null,
    val loadError: AppError? = null,
    /** Older pages read with Earlier messages; the open chat saves only its newest page. */
    val earlier: List<ChatPost> = emptyList(),
    val earlierRead: Boolean = false,
    val earlierCursor: String? = null,
    val loadingEarlier: Boolean = false,
    val onPhone: List<ChatPost> = emptyList(),
    /** Answers being written, by agent id. */
    val answers: Map<String, LiveAnswer> = emptyMap(),
    val draft: String = "",
    /** Agents picked from the @ menu for the draft: prefix to the "@Name" it inserted. */
    val picked: Map<String, String> = emptyMap(),
    val replyTo: ChatPost? = null,
    /** The steps an answer took, by post id, once its "n steps" was opened. */
    val steps: Map<String, List<TurnStep>> = emptyMap(),
    /** Posts an action is being sent for, so their buttons wait; [CHAT_BUSY] while a chat-level one is. */
    val busy: Set<String> = emptySet(),
    /** Tool calls whose Allow or Deny is on its way or arrived; a failed one leaves the set. */
    val asksAnswered: Set<String> = emptySet(),
    /** Switching to Auto with this many messages waiting asks whether to send them. */
    val askSendWaiting: Int? = null,
    val notice: ChatNotice? = null,
    /** The chat was archived, so the screen closes. */
    val closed: Boolean = false,
    /** Saved notes and tasks matching the title typed after "[[". */
    val notes: List<NoteSuggestion> = emptyList(),
    /** An answer just kept as a note or task; the shell's "Added to Notes" toast takes it, with Undo. */
    val saved: AddedItem? = null,
    /** The run that Run again just made; the screen opens it. */
    val newRun: AgentRun? = null
) {
    val chat: Chat? get() = view?.chat

    /** A chat-level action (Pause, Stop all, Send now, Rename) is on its way. */
    val chatBusy: Boolean get() = CHAT_BUSY in busy

    val posts: List<ChatPost> get() = earlier + view?.posts.orEmpty() + onPhone

    val queued: List<ChatPost> get() = view?.queued.orEmpty()

    val hasEarlier: Boolean get() = if (earlierRead) earlierCursor != null else view?.nextCursor != null

    /** The picked agents whose "@Name" is still in the draft. */
    val tagged: List<String> get() = picked.filterValues { AgentTags.has(draft, it) }.keys.toList()

    val suggestions: List<MentionSuggestion> get() = chat?.let { mentionSuggestions(it.members, draft) }.orEmpty()

    /** A post of this chat by id, or one of its recipients' message ids (a reply names either). */
    fun postOf(id: String): ChatPost? =
        (posts + queued).firstOrNull { post -> post.id == id || post.recipients.any { it.messageId == id } }
}

/** Whether this event changed the chat [chatId]; how a run stands decides what its chat says under the answer. */
private fun LiveEvent.isAbout(chatId: String, chat: Chat?): Boolean = when (this) {
    is LiveEvent.AgentChat -> this.chatId == chatId
    is LiveEvent.AgentSession -> chat?.members?.any { it.agentId == id } == true
    is LiveEvent.AgentRunChanged -> chat?.automation != null
    else -> false
}

private const val DRAFT_KEY = "draft"

/** Writes the draft to [saved] as it changes, so a half-typed message survives the app being stopped. */
private fun keepDraft(scope: CoroutineScope, state: StateFlow<AgentChatState>, saved: SavedStateHandle) {
    scope.launch { state.map { it.draft }.distinctUntilChanged().collect { saved[DRAFT_KEY] = it } }
}

/** The busy mark of an action on the chat itself rather than on one post. */
internal const val CHAT_BUSY = "chat"

/** The state without notice [id] once it has been shown; a newer notice stays. */
private fun AgentChatState.withoutNotice(id: Long): AgentChatState = if (notice?.id == id) copy(notice = null) else this

/** The state once [event], which nothing has to be asked for, happened. */
private fun AgentChatState.after(event: ChatEvent.OnScreen): AgentChatState = when (event) {
    is ChatEvent.Mention -> withMention(event.name)
    is ChatEvent.ReplyTo -> copy(replyTo = event.post)
    ChatEvent.CancelReply -> copy(replyTo = null)
    ChatEvent.SavedShown -> copy(saved = null)
    ChatEvent.RunOpened -> copy(newRun = null)
    ChatEvent.CancelMode -> copy(askSendWaiting = null)
    is ChatEvent.NoticeShown -> withoutNotice(event.id)
    ChatEvent.Archived -> copy(closed = true)
}

/** Marks [key] busy; false when it already was, so the second tap is dropped. */
private fun MutableStateFlow<AgentChatState>.markBusy(key: String): Boolean {
    if (key in value.busy) return false
    update { it.copy(busy = it.busy + key) }
    return true
}

sealed interface ChatEvent {
    /** Changes only what the screen shows; see [after]. */
    sealed interface OnScreen : ChatEvent

    data class Typed(val text: String) : ChatEvent

    data class Mention(val name: String) : OnScreen

    /** A note picked after "[[": its title closes the brackets. */
    data class LinkNote(val title: String) : ChatEvent

    data object Send : ChatEvent

    data class ReplyTo(val post: ChatPost) : OnScreen

    data object CancelReply : OnScreen

    /** The chat could not be exported for sharing; said in the chat's own toast. */
    data object ShareFailed : ChatEvent

    /** Keep an agent's answer as a note, or as a task in the Inbox. */
    data class Save(val post: ChatPost, val asTask: Boolean) : ChatEvent

    data object SavedShown : OnScreen

    data class Approve(val post: ChatPost) : ChatEvent

    data class SendEdited(val post: ChatPost, val body: String) : ChatEvent

    data class Decline(val post: ChatPost, val reason: String = "") : ChatEvent

    data class EditQueued(val post: ChatPost, val body: String) : ChatEvent

    data class RemoveQueued(val post: ChatPost) : ChatEvent

    data class SendAgain(val post: ChatPost) : ChatEvent

    /** Run the failed or stopped run [runId] again; [post] is its prompt. */
    data class RunAgain(val post: ChatPost, val runId: String) : ChatEvent

    /** The new run was opened. */
    data object RunOpened : OnScreen

    data class SetMode(val mode: ChatMode) : ChatEvent

    data class ConfirmMode(val sendWaiting: Boolean) : ChatEvent

    data object CancelMode : OnScreen

    data object Resume : ChatEvent

    data object Pause : ChatEvent

    /** Stop every answer being written in this chat. */
    data object StopAll : ChatEvent

    /** Allow or deny the tool call an agent waits on (permissions "Ask me"). */
    data class AnswerAsk(val ask: ToolAsk, val allow: Boolean) : ChatEvent

    /** Stop the answer being written here so the queued messages go next. */
    data object SendNow : ChatEvent

    data class Rename(val name: String) : ChatEvent

    /** The chat was archived (through the catalog, whose toast offers Undo), so the screen closes. */
    data object Archived : OnScreen

    /** The screen came into view ([shown]) or left it; only a chat on show is marked read. */
    data class Shown(val shown: Boolean) : ChatEvent

    data class LoadSteps(val postId: String) : ChatEvent

    data object LoadEarlier : ChatEvent

    data object Refresh : ChatEvent

    data class NoticeShown(val id: Long) : OnScreen
}

/** One open chat: its posts, approvals and queue from the server, messages still on this phone, and live answers. */
class AgentChatViewModel(
    private val store: AgentChatStore,
    live: Flow<LiveEvent>,
    private val chatId: String,
    private val now: () -> Instant = Instant::now,
    private val saver: AnswerSaver? = null,
    notes: NoteSuggester = NoteSuggester { _, _ -> emptyList() },
    private val runAgain: suspend (String) -> AppResult<AgentRun> = { AppResult.Failure(AppError.Offline) },
    savedState: SavedStateHandle = SavedStateHandle()
) : ViewModel() {
    private val resource = store.chatView(chatId)
    private val mutableState = MutableStateFlow(AgentChatState(draft = savedState[DRAFT_KEY] ?: ""))
    private val draftNotes =
        DraftNotes(viewModelScope, notes) { found -> mutableState.update { it.copy(notes = found) } }
    val state: StateFlow<AgentChatState> = mutableState.asStateFlow()
    private var noticeIds = 0L
    private var shown = false
    private val readMarks = ReadMarks(viewModelScope) { store.markRead(chatId) }

    /** Asks to read the chat again; asks that arrive while a read is under way become one more read. */
    private val reads = MutableSharedFlow<Unit>(extraBufferCapacity = 1, onBufferOverflow = BufferOverflow.DROP_OLDEST)

    init {
        keepDraft(viewModelScope, mutableState, savedState)
        viewModelScope.launch {
            reads.collect {
                val error = resource.refresh().errorOrNull()
                mutableState.update { it.copy(loadError = error.takeIf { _ -> it.view == null }) }
            }
        }
        viewModelScope.launch {
            resource.observe().collect { saved -> saved?.let { showView(it.value) } }
        }
        viewModelScope.launch {
            store.queuedOnPhone(chatId).collect { mine -> mutableState.update { it.copy(onPhone = mine) } }
        }
        viewModelScope.launch { live.collect(::onLive) }
    }

    fun onEvent(event: ChatEvent) {
        when (event) {
            is ChatEvent.Typed -> {
                mutableState.update { it.copy(draft = event.text) }
                draftNotes.typed(event.text)
            }
            is ChatEvent.LinkNote -> {
                mutableState.update { it.copy(draft = completeLink(it.draft, event.title)) }
                draftNotes.typed(mutableState.value.draft)
            }
            ChatEvent.Send -> send()
            is ChatEvent.Save -> save(event.post, event.asTask)
            is ChatEvent.SetMode -> setMode(event.mode)
            is ChatEvent.ConfirmMode -> confirmMode(event.sendWaiting)
            is ChatEvent.LoadSteps -> loadSteps(event.postId)
            ChatEvent.LoadEarlier -> loadEarlier()
            ChatEvent.Refresh -> refresh()
            is ChatEvent.Shown -> {
                shown = event.shown
                markReadIfSeen()
            }
            ChatEvent.ShareFailed -> notice(ChatNotice.Kind.SHARE_FAILED)
            ChatEvent.Resume, ChatEvent.Pause, ChatEvent.SendNow, ChatEvent.StopAll, is ChatEvent.AnswerAsk,
            is ChatEvent.Rename ->
                actOnChat(event)
            is ChatEvent.OnScreen -> mutableState.update { it.after(event) }
            else -> actOnPost(event)
        }
    }

    /** Approve, edit, decline, remove or send again one message. */
    private fun actOnPost(event: ChatEvent) {
        val chat = state.value.chat ?: return
        when (event) {
            is ChatEvent.Approve -> perform(event.post, { store.approve(listOf(heldId(event.post))) }) {
                notice(ChatNotice.Kind.SENT, recipientsOf(event.post), preview(event.post.body))
            }
            is ChatEvent.SendEdited -> perform(event.post, { store.sendEdited(heldId(event.post), event.body) }) {
                notice(ChatNotice.Kind.SENT, recipientsOf(event.post), preview(event.body))
            }
            is ChatEvent.Decline -> perform(event.post, { store.decline(heldId(event.post), event.reason) }) {
                notice(ChatNotice.Kind.NOT_SENT, event.post.author, recipientsOf(event.post))
            }
            is ChatEvent.EditQueued -> editQueued(event.post, event.body)
            is ChatEvent.RemoveQueued -> perform(event.post, { store.removeQueued(heldId(event.post)) }) {
                notice(ChatNotice.Kind.REMOVED, preview(event.post.body), undo = { repost(chat, event.post) })
            }
            // The picked agents go with it, so it still reaches them after a rename.
            is ChatEvent.SendAgain -> perform(event.post, {
                store.post(chat, event.post.body, event.post.replyTo, event.post.mentions)
            }) { }
            is ChatEvent.RunAgain -> perform(event.post, {
                runAgain(event.runId).map { run -> mutableState.update { it.copy(newRun = run) } }
            }) { }
            else -> Unit
        }
    }

    /** Resume, rename or archive the chat. */
    private fun actOnChat(event: ChatEvent) {
        val chat = state.value.chat ?: return
        when (event) {
            ChatEvent.Resume -> perform(null, { store.resume(chat.id) }) { notice(ChatNotice.Kind.RESUMED, chat.title) }
            ChatEvent.Pause -> perform(null, { store.pause(chat.id) }) {
                notice(ChatNotice.Kind.PAUSED, chat.title, undo = { onEvent(ChatEvent.Resume) })
            }
            ChatEvent.StopAll -> perform(null, { store.stopAnswers(chat.id) }) {
                notice(ChatNotice.Kind.STOPPED_ALL, chat.title)
            }
            is ChatEvent.AnswerAsk -> answerAsk(chat, event)
            ChatEvent.SendNow -> {
                val first = state.value.queued.firstOrNull()?.body.orEmpty()
                perform(null, { store.sendNow(chat.id) }) { notice(ChatNotice.Kind.SENT_NOW, preview(first)) }
            }
            is ChatEvent.Rename -> perform(null, { store.rename(chat.id, event.name) }) {
                notice(ChatNotice.Kind.RENAMED, event.name)
            }
            else -> Unit
        }
    }

    /** One answer per tool call: a second tap waits, and a failure lets you answer again. */
    private fun answerAsk(chat: Chat, event: ChatEvent.AnswerAsk) {
        val id = event.ask.id
        if (id in state.value.asksAnswered) return
        mutableState.update { it.copy(asksAnswered = it.asksAnswered + id) }
        viewModelScope.launch {
            store.answerAsk(chat.id, id, event.allow).errorOrNull()?.let { error ->
                mutableState.update { it.copy(asksAnswered = it.asksAnswered - id) }
                fail(error)
            } ?: notice(if (event.allow) ChatNotice.Kind.ALLOWED else ChatNotice.Kind.DENIED, event.ask.label)
            refresh()
        }
    }

    /** Sends one call for [post] (null for the chat), keeps its buttons waiting meanwhile and reads the chat again. */
    private fun perform(post: ChatPost?, call: suspend () -> AppResult<Unit>, done: () -> Unit) {
        // A second tap while the first is on its way does nothing; the chat's own actions share one mark.
        val key = post?.id ?: CHAT_BUSY
        if (!mutableState.markBusy(key)) return
        viewModelScope.launch {
            val result = call()
            mutableState.update { it.copy(busy = it.busy - key) }
            result.errorOrNull()?.let { fail(it) } ?: done()
            refresh()
        }
    }

    private fun editQueued(post: ChatPost, body: String) {
        val text = body.trim()
        if (text.isEmpty() || text == post.body) return
        viewModelScope.launch {
            when (val result = store.editQueued(heldId(post), text)) {
                is AppResult.Success -> notice(ChatNotice.Kind.CHANGED, preview(text))
                // The agent started on it meanwhile, so it left the queue for the chat.
                is AppResult.Failure -> if (result.error is AppError.Conflict) {
                    notice(ChatNotice.Kind.ALREADY_STARTED, preview(text))
                } else {
                    fail(result.error)
                }
            }
            refresh()
        }
    }

    private fun repost(chat: Chat, post: ChatPost) {
        viewModelScope.launch { store.post(chat, post.body, post.replyTo, post.mentions).errorOrNull()?.let(::fail) }
    }

    private fun send() {
        val current = state.value
        val chat = current.chat ?: return
        val body = current.draft.trim()
        if (body.isEmpty()) return
        mutableState.update { it.copy(draft = "", replyTo = null, picked = emptyMap()) }
        viewModelScope.launch {
            store.post(chat, body, current.replyTo?.id, current.tagged).errorOrNull()?.let { error ->
                // Give the text back unless something new was typed meanwhile.
                mutableState.update { if (it.draft.isEmpty()) it.withDraftOf(current) else it }
                fail(error)
            }
        }
    }

    private fun setMode(mode: ChatMode) {
        val chat = state.value.chat ?: return
        if (mode == chat.mode) return
        if (mode == ChatMode.AUTO && chat.waiting > 0) {
            mutableState.update { it.copy(askSendWaiting = chat.waiting) }
        } else {
            changeMode(chat, mode, sendWaiting = false)
        }
    }

    private fun confirmMode(sendWaiting: Boolean) {
        val chat = state.value.chat ?: return
        mutableState.update { it.copy(askSendWaiting = null) }
        changeMode(chat, ChatMode.AUTO, sendWaiting)
    }

    private fun changeMode(chat: Chat, mode: ChatMode, sendWaiting: Boolean) {
        val kind = if (mode == ChatMode.AUTO) ChatNotice.Kind.MODE_AUTO else ChatNotice.Kind.MODE_APPROVE
        perform(null, { store.setMode(chat.id, mode, sendWaiting) }) { notice(kind, chat.title) }
    }

    private fun loadSteps(postId: String) {
        if (postId in state.value.steps) return
        viewModelScope.launch {
            when (val result = store.steps(postId)) {
                is AppResult.Success -> mutableState.update { it.copy(steps = it.steps + (postId to result.value)) }
                is AppResult.Failure -> fail(result.error)
            }
        }
    }

    private fun loadEarlier() {
        val current = state.value
        val first = current.posts.firstOrNull() ?: return
        if (current.loadingEarlier || !current.hasEarlier) return
        mutableState.update { it.copy(loadingEarlier = true) }
        viewModelScope.launch {
            when (val result = store.earlier(chatId, first.id)) {
                is AppResult.Success -> mutableState.update { it.withEarlier(result.value) }
                is AppResult.Failure -> {
                    mutableState.update { it.copy(loadingEarlier = false) }
                    fail(result.error)
                }
            }
        }
    }

    private fun refresh() {
        reads.tryEmit(Unit)
    }

    private fun onLive(event: LiveEvent) {
        when (event) {
            is LiveEvent.AgentChat, is LiveEvent.AgentSession, is LiveEvent.AgentRunChanged ->
                if (event.isAbout(chatId, state.value.chat)) refresh()
            is LiveEvent.AgentProgress -> if (event.chatId == chatId) progress(event)
            is LiveEvent.AgentUsage, LiveEvent.ItemsChanged -> Unit
            LiveEvent.Gap -> {
                // What was streamed may have gaps of its own; the chat's answer brings back what is still running.
                mutableState.update { it.copy(answers = emptyMap()) }
                refresh()
            }
        }
    }

    private fun progress(event: LiveEvent.AgentProgress) {
        var reread = false
        mutableState.update { current -> current.withProgress(event, now()).also { reread = it.second }.first }
        if (reread) refresh()
    }

    private fun showView(view: ChatView) {
        mutableState.update { it.showing(view, now()) }
        markReadIfSeen()
    }

    /** What is on show is read; a failed mark is left for the next read of the chat to try again. */
    private fun markReadIfSeen() {
        if (shown && state.value.chat?.unread == true) readMarks.request()
    }

    private fun save(post: ChatPost, asTask: Boolean) {
        val saver = saver ?: return
        viewModelScope.launch {
            when (val result = saver.save(post, asTask)) {
                is AppResult.Success -> mutableState.update { it.copy(saved = result.value) }
                is AppResult.Failure -> fail(result.error)
            }
        }
    }

    private fun notice(kind: ChatNotice.Kind, vararg words: String, undo: (() -> Unit)? = null) =
        mutableState.update { it.copy(notice = ChatNotice(++noticeIds, kind, words.toList(), undo)) }

    private fun fail(error: AppError) =
        mutableState.update { it.copy(notice = ChatNotice(++noticeIds, ChatNotice.Kind.FAILED, error = error)) }
}

/** The message a held or queued post stands for (one recipient each). */
private fun AgentChatState.withMention(name: String): AgentChatState {
    val member = chat?.members?.firstOrNull { it.name == name }
    return copy(
        draft = completeMention(draft, name),
        picked = if (member == null) picked else picked + (member.prefix to "@$name")
    )
}

/**
 * [event]'s progress merged into the answers being written; the second value says the chat must be read again:
 * the turn ended, or events were lost between this one and the last (the chat's answer so far fills the gap).
 */
private fun AgentChatState.withProgress(event: LiveEvent.AgentProgress, at: Instant): Pair<AgentChatState, Boolean> {
    if (event.done) return copy(answers = answers - event.agentId) to true
    val (merged, lost) = answers.plusProgress(event, at)
    return copy(answers = merged) to lost
}

/** [page], read with Earlier messages, put before what this chat holds. */
private fun AgentChatState.withEarlier(page: ChatView) = copy(
    earlier = page.posts + earlier,
    earlierRead = true,
    earlierCursor = page.nextCursor,
    loadingEarlier = false
)

private fun AgentChatState.withDraftOf(sent: AgentChatState) =
    copy(draft = sent.draft.trim(), replyTo = sent.replyTo, picked = sent.picked)

private fun heldId(post: ChatPost): String = post.recipients.firstOrNull()?.messageId ?: post.id

private fun recipientsOf(post: ChatPost): String = post.recipients.joinToString(", ") { it.name }

private const val PREVIEW_CHARS = 60

/** The chat's answer so far, then the live events after it; a live answer already further along stays. */
/** The answers with [event] added, and whether events were lost before it (it then waits for the gap). */
internal fun Map<String, LiveAnswer>.plusProgress(
    event: LiveEvent.AgentProgress,
    now: Instant
): Pair<Map<String, LiveAnswer>, Boolean> {
    val before = this[event.agentId]?.takeIf { it.turnId == event.turnId }
        ?: LiveAnswer(event.agentId, event.turnId, "", "", emptyList(), 0, now)
    val answer = before.plus(event)
    return if (answer != null) {
        (this + (event.agentId to answer)) to false
    } else {
        (this + (event.agentId to before.copy(waiting = before.waiting + event))) to true
    }
}

/** [view] on show, with each answer it lists seeded from it. */
internal fun AgentChatState.showing(view: ChatView, now: Instant): AgentChatState {
    val seeded = view.progress.associate { it.agentId to seed(it, answers[it.agentId], now) }
    // An answer the stream started since the last read stays; one the chat stopped listing is over.
    val listedBefore = this.view?.progress.orEmpty().map { it.agentId }.toSet()
    val streamed = answers.filterKeys { it !in seeded && it !in listedBefore }
    return copy(view = view, loadError = null, answers = streamed + seeded)
}

internal fun seed(progress: TurnProgress, live: LiveAnswer?, now: Instant): LiveAnswer {
    val same = live?.takeIf { it.turnId == progress.turnId }
    if (same != null && same.part >= progress.part) return same
    val read = LiveAnswer(
        progress.agentId,
        progress.turnId,
        progress.text,
        progress.thinking,
        progress.steps,
        progress.moreSteps,
        same?.since ?: now,
        progress.part,
        stableLines = progress.stableLines,
        asking = progress.asking
    )
    return same?.waiting.orEmpty().sortedBy { it.part }.fold(read) { answer, event ->
        answer.plus(event) ?: answer.copy(waiting = answer.waiting + event)
    }
}

/** The first line of a post as plain words, for toasts, quotes and rows (the server's previews read the same). */
internal fun preview(body: String): String = Markdown.messagePreview(body, PREVIEW_CHARS)

/** Steps replace by id and new ones go last, so a step that finished keeps its place. */
private fun mergeSteps(before: List<TurnStep>, changed: List<TurnStep>): List<TurnStep> {
    val byId = changed.associateBy { it.id }
    return before.map { byId[it.id] ?: it } + changed.filter { step -> before.none { it.id == step.id } }
}
