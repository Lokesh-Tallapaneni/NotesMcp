package app.notesmcp.android.ui.feature.lists

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.outbox.NoOutbox
import app.notesmcp.android.data.repository.AgentChatStore
import app.notesmcp.android.data.repository.Cached
import app.notesmcp.android.data.repository.Resource
import app.notesmcp.android.domain.model.AgentRun
import app.notesmcp.android.domain.model.AgentState
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.model.ChatKind
import app.notesmcp.android.domain.model.ChatMember
import app.notesmcp.android.domain.model.ChatMode
import app.notesmcp.android.domain.model.ChatPost
import app.notesmcp.android.domain.model.ChatView
import app.notesmcp.android.domain.model.HeldReason
import app.notesmcp.android.domain.model.LiveEvent
import app.notesmcp.android.domain.model.MessageStatus
import app.notesmcp.android.domain.model.Recipient
import app.notesmcp.android.domain.model.RunPage
import app.notesmcp.android.domain.model.RunStatus
import app.notesmcp.android.domain.model.StepOutcome
import app.notesmcp.android.domain.model.ToolAsk
import app.notesmcp.android.domain.model.TurnProgress
import app.notesmcp.android.domain.model.TurnStep
import app.notesmcp.android.domain.quickadd.AddedPlace
import java.time.Instant
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class AgentChatScreenTest {
    private val at = Instant.parse("2026-12-13T10:00:00Z")
    private val planner = ChatMember("Kp3Lr7Qa", "Planner", "a1", AgentState.WORKING, "Answering a message")
    private val builder = ChatMember("Bd9Xy2Wq", "Builder", "a2", AgentState.IDLE, "Ready")
    private val chat = Chat(
        "group:01JF", ChatKind.GROUP, "Launch", ChatMode.APPROVE, paused = false, archived = false,
        members = listOf(planner, builder), lastActivityAt = at, preview = null, previewAuthor = null, waiting = 1
    )

    private fun post(id: String, body: String, mine: Boolean = true, held: HeldReason? = null, status: MessageStatus) =
        ChatPost(
            id, chat.id, if (mine) "You" else "Planner", if (mine) "person" else planner.prefix, mine, body, at,
            replyTo = null, mentions = emptyList(), mentionsAll = false, held = held, editedBy = null, notice = false,
            recipients = listOf(Recipient("m-$id", builder.prefix, "Builder", status, null)), steps = 0
        )

    private val queued = post("q1", "Also check the tests", status = MessageStatus.QUEUED)
    private val heldPost = post(
        "h1",
        "Builder, ship it",
        mine = false,
        held = HeldReason.APPROVAL,
        status = MessageStatus.WAITING_FOR_APPROVAL
    )

    private fun view(
        posts: List<ChatPost>,
        queued: List<ChatPost> = emptyList(),
        progress: List<TurnProgress> = emptyList()
    ) =
        ChatView(
            chat,
            posts,
            queued,
            held = posts.filter {
                it.held != null
            }.map { it.id },
            progress,
            nextCursor = null
        )

    private class FakeResource(first: ChatView) : Resource<ChatView> {
        val saved = MutableStateFlow<Cached<ChatView>?>(Cached(first, Instant.EPOCH))
        var refreshes = 0
        var next: ChatView? = null

        override fun observe(): Flow<Cached<ChatView>?> = saved

        override suspend fun refresh(): AppResult<Unit> {
            refreshes++
            next?.let { saved.value = Cached(it, Instant.EPOCH) }
            return AppResult.Success(Unit)
        }
    }

    private class FakeStore(val resource: FakeResource) : AgentChatStore {
        val calls = mutableListOf<String>()
        val onPhone = MutableStateFlow<List<ChatPost>>(emptyList())

        override fun chatView(chatId: String): Resource<ChatView> = resource

        override fun queuedOnPhone(chatId: String): Flow<List<ChatPost>> = onPhone

        override suspend fun post(chat: Chat, body: String, replyTo: String?, mentions: List<String>): AppResult<Unit> =
            ok("post $body ${replyTo.orEmpty()}" + if (mentions.isEmpty()) "" else " $mentions")

        override suspend fun steps(postId: String): AppResult<List<TurnStep>> =
            AppResult.Success(listOf(TurnStep("s1", "Read a.py", StepOutcome.DONE)))

        override suspend fun setMode(chatId: String, mode: ChatMode, sendWaiting: Boolean) = ok(
            "mode $mode $sendWaiting"
        )

        override suspend fun resume(chatId: String) = ok("resume")

        override suspend fun pause(chatId: String) = ok("pause")

        override suspend fun rename(chatId: String, name: String) = ok("rename $name")

        override suspend fun approve(messageIds: List<String>) = ok("approve $messageIds")

        override suspend fun sendEdited(messageId: String, body: String) = ok("send-edited $messageId $body")

        override suspend fun decline(messageId: String, reason: String?) = ok("decline $messageId ($reason)")

        override suspend fun editQueued(messageId: String, body: String) = ok("edit $messageId $body")

        override suspend fun removeQueued(messageId: String) = ok("remove $messageId")

        override suspend fun sendNow(chatId: String) = ok("send now")

        /** While set, a chat-level call (Stop all) waits for it: a request still on its way. */
        var chatGate: CompletableDeferred<Unit>? = null

        override suspend fun stopAnswers(chatId: String): AppResult<Unit> {
            val answer = ok("stop all")
            chatGate?.await()
            return answer
        }

        /** While set, answering a tool call fails, as when the phone is offline. */
        var askFails = false

        override suspend fun answerAsk(chatId: String, askId: String, allow: Boolean): AppResult<Unit> =
            if (askFails) {
                AppResult.Failure(AppError.NotFound)
            } else {
                ok("${if (allow) "allow" else "deny"} $askId")
            }

        /** While set, a read mark waits for it: a request still on its way to the server. */
        var markGate: CompletableDeferred<Unit>? = null

        override suspend fun markRead(chatId: String): AppResult<Unit> {
            val answer = ok("read $chatId")
            markGate?.await()
            return answer
        }

        override suspend fun earlier(chatId: String, before: String) = AppResult.Success(view(emptyList()))

        private fun ok(call: String): AppResult<Unit> {
            calls += call
            return AppResult.Success(Unit)
        }

        private fun view(posts: List<ChatPost>) =
            ChatView(resource.saved.value!!.value.chat, posts, emptyList(), emptyList(), emptyList(), null)
    }

    private val live = MutableSharedFlow<LiveEvent>(extraBufferCapacity = 16)
    private lateinit var resource: FakeResource
    private lateinit var store: FakeStore
    private lateinit var model: AgentChatViewModel

    private fun open(first: ChatView) {
        resource = FakeResource(first)
        store = FakeStore(resource)
        model = AgentChatViewModel(store, live, chat.id, now = { at })
    }

    @Before
    fun setUp() {
        Dispatchers.setMain(UnconfinedTestDispatcher())
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun `an_answer_saved_as_a_task_goes_to_the_shell_toast_once`() {
        val answer = post("p9", "## Release steps\n\n1. Tag it", mine = false, status = MessageStatus.ANSWERED)
        resource = FakeResource(view(listOf(answer)))
        store = FakeStore(resource)
        val outbox = NoOutbox()
        model = AgentChatViewModel(store, live, chat.id, now = { at }, saver = AnswerSaver(outbox) { true })
        model.onEvent(ChatEvent.Save(answer, asTask = true))
        val saved = model.state.value.saved
        assertEquals("Release steps", saved?.title)
        assertEquals(AddedPlace.Inbox, saved?.place)
        assertEquals(true, outbox.created?.isTask)
        assertTrue(outbox.created!!.body.startsWith("## Release steps"))
        model.onEvent(ChatEvent.SavedShown)
        assertNull(model.state.value.saved)
    }

    @Test
    fun `open_brackets_suggest_saved_notes_and_picking_one_completes_it`() {
        open(view(emptyList()))
        val titles = NoteSuggester { text, _ ->
            listOf(NoteSuggestion("Release plan", isTask = false), NoteSuggestion("Release v2", isTask = true))
                .filter { it.title.contains(text, ignoreCase = true) }
        }
        model = AgentChatViewModel(store, live, chat.id, now = { at }, notes = titles)
        model.onEvent(ChatEvent.Typed("Follow [[plan"))
        assertEquals(listOf("Release plan"), model.state.value.notes.map { it.title })
        model.onEvent(ChatEvent.LinkNote("Release plan"))
        assertEquals("Follow [[Release plan]] ", model.state.value.draft)
        assertTrue(model.state.value.notes.isEmpty())
        model.onEvent(ChatEvent.Typed("Follow [[Release plan]] ok"))
        assertTrue(model.state.value.notes.isEmpty())
    }

    @Test
    fun `queued_message_moves_into_chat_on_pickup`() {
        open(view(emptyList(), queued = listOf(queued)))
        assertEquals(listOf(queued.id), model.state.value.queued.map { it.id })
        resource.next =
            view(listOf(queued.copy(recipients = listOf(queued.recipients[0].copy(status = MessageStatus.READ)))))
        live.tryEmit(LiveEvent.AgentChat(chat.id, "status"))
        assertEquals(1, resource.refreshes)
        assertEquals(emptyList<ChatPost>(), model.state.value.queued)
        assertEquals(listOf(queued.id), model.state.value.posts.map { it.id })
    }

    @Test
    fun `a half typed message comes back after the app was stopped`() {
        val saved = androidx.lifecycle.SavedStateHandle()
        resource = FakeResource(view(emptyList()))
        store = FakeStore(resource)
        AgentChatViewModel(store, live, chat.id, now = {
            at
        }, savedState = saved).onEvent(ChatEvent.Typed("Check the "))
        val again = AgentChatViewModel(store, live, chat.id, now = { at }, savedState = saved)
        assertEquals("Check the ", again.state.value.draft)
    }

    @Test
    fun `an unread chat is marked read only while it is on show`() {
        val unread = view(emptyList()).let { it.copy(chat = it.chat.copy(unread = true)) }
        open(unread)
        assertEquals(emptyList<String>(), store.calls)
        model.onEvent(ChatEvent.Shown(true))
        assertEquals(listOf("read ${chat.id}"), store.calls)
        model.onEvent(ChatEvent.Shown(false))
        resource.next = unread
        live.tryEmit(LiveEvent.AgentChat(chat.id, "post"))
        assertEquals(listOf("read ${chat.id}"), store.calls)
    }

    @Test
    fun `finished blocks of a live answer only grow`() {
        val answer = LiveAnswer("a1", "t1", "", "", emptyList(), 0, at)
        fun event(part: Int, text: String, stable: Int) =
            LiveEvent.AgentProgress("a1", "t1", chat.id, text, "", emptyList(), 0, part, false, stable)
        val grown = answer.plus(event(1, "# Plan\n\nHal", 2))!!.plus(event(2, "f", 0))!!
        assertEquals("# Plan\n\nHalf", grown.text)
        assertEquals(2, grown.stableLines)
    }

    @Test
    fun `brackets never offer a title a link cannot carry`() {
        open(view(emptyList()))
        val titles = NoteSuggester { _, _ ->
            listOf(
                NoteSuggestion("Plan|Q3", isTask = false),
                NoteSuggestion("Plan [draft]", isTask = false),
                NoteSuggestion("Plan Q4", isTask = true)
            )
        }
        model = AgentChatViewModel(store, live, chat.id, now = { at }, notes = titles)
        model.onEvent(ChatEvent.Typed("See [[Plan"))
        assertEquals(listOf("Plan Q4"), model.state.value.notes.map { it.title })
    }

    @Test
    fun `a message that arrives while a read mark is on its way is marked once that mark is done`() {
        val unread = view(emptyList()).let { it.copy(chat = it.chat.copy(unread = true)) }
        open(unread)
        val gate = CompletableDeferred<Unit>()
        store.markGate = gate
        model.onEvent(ChatEvent.Shown(true))
        val answer = post("p7", "Done", mine = false, status = MessageStatus.ANSWERED)
        resource.next = view(listOf(answer)).let { it.copy(chat = it.chat.copy(unread = true)) }
        live.tryEmit(LiveEvent.AgentChat(chat.id, "post"))
        assertEquals(listOf("p7"), model.state.value.view?.posts?.map { it.id })
        assertEquals(listOf("read ${chat.id}"), store.calls)
        gate.complete(Unit)
        // One more mark for the update it skipped, and no loop on the stale unread flag after that.
        assertEquals(listOf("read ${chat.id}", "read ${chat.id}"), store.calls)
    }

    @Test
    fun `a second tap on a chat action while the first is on its way sends nothing`() {
        open(view(emptyList()))
        val gate = CompletableDeferred<Unit>()
        store.chatGate = gate
        model.onEvent(ChatEvent.StopAll)
        assertTrue(model.state.value.chatBusy)
        model.onEvent(ChatEvent.StopAll)
        model.onEvent(ChatEvent.Pause)
        assertEquals(listOf("stop all"), store.calls)
        gate.complete(Unit)
        assertFalse(model.state.value.chatBusy)
        model.onEvent(ChatEvent.Pause)
        assertEquals(listOf("stop all", "pause"), store.calls)
    }

    @Test
    fun `a read chat is not marked again`() {
        open(view(emptyList()))
        model.onEvent(ChatEvent.Shown(true))
        assertEquals(emptyList<String>(), store.calls)
    }

    @Test
    fun `events about other chats are ignored`() {
        open(view(emptyList()))
        live.tryEmit(LiveEvent.AgentChat("direct:other", "post"))
        assertEquals(0, resource.refreshes)
    }

    @Test
    fun `approval_card_actions_call_the_api`() {
        open(view(listOf(heldPost)))
        model.onEvent(ChatEvent.Approve(heldPost))
        model.onEvent(ChatEvent.SendEdited(heldPost, "Ship it after the tests"))
        model.onEvent(ChatEvent.Decline(heldPost, "not the billing code"))
        assertEquals(
            listOf("approve [m-h1]", "send-edited m-h1 Ship it after the tests", "decline m-h1 (not the billing code)"),
            store.calls
        )
        assertEquals(ChatNotice.Kind.NOT_SENT, model.state.value.notice?.kind)
        assertEquals(listOf("Planner", "Builder"), model.state.value.notice?.words)
    }

    @Test
    fun `progress_text_grows_and_collapses_on_done`() {
        open(
            view(emptyList(), progress = listOf(TurnProgress("a1", "t1", chat.id, "Hel", "", emptyList(), 0, part = 1)))
        )
        assertEquals("Hel", model.state.value.answers.getValue("a1").text)
        live.tryEmit(progress("lo", steps = listOf(TurnStep("s1", "Read a.py", StepOutcome.RUNNING))))
        live.tryEmit(progress(" there", steps = listOf(TurnStep("s1", "Read a.py", StepOutcome.DONE))))
        val answer = model.state.value.answers.getValue("a1")
        assertEquals("Hello there", answer.text)
        assertEquals(listOf(StepOutcome.DONE), answer.steps.map { it.outcome })
        live.tryEmit(progress("", done = true))
        assertTrue(model.state.value.answers.isEmpty())
        assertEquals(1, resource.refreshes)
    }

    @Test
    fun `an event heard twice is added once`() {
        open(
            view(emptyList(), progress = listOf(TurnProgress("a1", "t1", chat.id, "Hel", "", emptyList(), 0, part = 1)))
        )
        val lo = progress("lo")
        live.tryEmit(lo)
        live.tryEmit(lo)
        assertEquals("Hello", model.state.value.answers.getValue("a1").text)
        assertEquals(0, resource.refreshes)
    }

    @Test
    fun `an event after a gap waits for the chat, then follows what it brings`() {
        open(
            view(emptyList(), progress = listOf(TurnProgress("a1", "t1", chat.id, "Hel", "", emptyList(), 0, part = 1)))
        )
        // Event 2 ("lo") never arrives; the chat read after the gap holds it.
        resource.next =
            view(
                emptyList(),
                progress = listOf(TurnProgress("a1", "t1", chat.id, "Hello", "", emptyList(), 0, part = 2))
            )
        live.tryEmit(progress(" there", part = 3))
        assertEquals(1, resource.refreshes)
        assertEquals("Hello there", model.state.value.answers.getValue("a1").text)
    }

    @Test
    fun `gap_refetches_the_open_chat`() {
        open(
            view(emptyList(), progress = listOf(TurnProgress("a1", "t1", chat.id, "Hel", "", emptyList(), 0, part = 1)))
        )
        live.tryEmit(LiveEvent.Gap)
        assertEquals(1, resource.refreshes)
    }

    @Test
    fun `sending clears the box and the reply, and goes through the queue on the phone`() {
        open(view(listOf(heldPost)))
        model.onEvent(ChatEvent.ReplyTo(heldPost))
        model.onEvent(ChatEvent.Typed("Looks good"))
        model.onEvent(ChatEvent.Send)
        assertEquals(listOf("post Looks good h1"), store.calls)
        assertEquals("", model.state.value.draft)
        assertNull(model.state.value.replyTo)
    }

    @Test
    fun `an agent picked from the menu is sent by id`() {
        open(view(emptyList()))
        model.onEvent(ChatEvent.Typed("@Pl"))
        model.onEvent(ChatEvent.Mention("Planner"))
        model.onEvent(ChatEvent.Typed("@Planner plan it"))
        model.onEvent(ChatEvent.Send)
        assertEquals(listOf("post @Planner plan it  [${planner.prefix}]"), store.calls)
    }

    @Test
    fun `a pick whose name was deleted from the text is not sent`() {
        open(view(emptyList()))
        model.onEvent(ChatEvent.Typed("@Pl"))
        model.onEvent(ChatEvent.Mention("Planner"))
        model.onEvent(ChatEvent.Typed("plan it"))
        model.onEvent(ChatEvent.Send)
        model.onEvent(ChatEvent.Typed("@Planner again"))
        model.onEvent(ChatEvent.Send)
        assertEquals(listOf("post plan it ", "post @Planner again "), store.calls)
    }

    @Test
    fun `a blank message is not sent`() {
        open(view(emptyList()))
        model.onEvent(ChatEvent.Typed("   "))
        model.onEvent(ChatEvent.Send)
        assertEquals(emptyList<String>(), store.calls)
    }

    @Test
    fun `removing a queued message offers Undo, which posts it again`() {
        open(view(emptyList(), queued = listOf(queued)))
        model.onEvent(ChatEvent.RemoveQueued(queued))
        val notice = model.state.value.notice!!
        assertEquals(ChatNotice.Kind.REMOVED, notice.kind)
        notice.undo!!.invoke()
        assertEquals(listOf("remove m-q1", "post Also check the tests "), store.calls)
    }

    @Test
    fun `pausing names the chat and Undo resumes it`() {
        open(view(emptyList()))
        model.onEvent(ChatEvent.Pause)
        val notice = model.state.value.notice!!
        assertEquals(ChatNotice.Kind.PAUSED, notice.kind)
        assertEquals(listOf(chat.title), notice.words)
        notice.undo!!.invoke()
        assertEquals(listOf("pause", "resume"), store.calls)
    }

    @Test
    fun `stop all names the chat`() {
        open(view(emptyList()))
        model.onEvent(ChatEvent.StopAll)
        assertEquals(listOf("stop all"), store.calls)
        assertEquals(ChatNotice.Kind.STOPPED_ALL, model.state.value.notice?.kind)
        assertEquals(listOf(chat.title), model.state.value.notice?.words)
    }

    @Test
    fun `allow and deny answer the tool call and name it`() {
        open(view(emptyList()))
        val ask = ToolAsk("k1", "Run npm test", "npm test")
        model.onEvent(ChatEvent.AnswerAsk(ask, allow = true))
        assertEquals(ChatNotice.Kind.ALLOWED, model.state.value.notice?.kind)
        assertEquals(listOf("Run npm test"), model.state.value.notice?.words)
        // One answer per tool call: a second tap on the same card sends nothing.
        model.onEvent(ChatEvent.AnswerAsk(ask, allow = false))
        model.onEvent(ChatEvent.AnswerAsk(ToolAsk("k2", "Edit app.py", "app.py"), allow = false))
        assertEquals(listOf("allow k1", "deny k2"), store.calls)
        assertEquals(ChatNotice.Kind.DENIED, model.state.value.notice?.kind)
    }

    @Test
    fun `an answer that failed to send can be given again`() {
        open(view(emptyList()))
        val ask = ToolAsk("k1", "Run npm test", "npm test")
        store.askFails = true
        model.onEvent(ChatEvent.AnswerAsk(ask, allow = true))
        assertFalse("k1" in model.state.value.asksAnswered)
        store.askFails = false
        model.onEvent(ChatEvent.AnswerAsk(ask, allow = true))
        assertEquals(listOf("allow k1"), store.calls)
        assertTrue("k1" in model.state.value.asksAnswered)
    }

    @Test
    fun `send again keeps the agents that were picked`() {
        val stopped = post("m9", "@Planner plan it", status = MessageStatus.STOPPED).copy(mentions = listOf("nmcp_w"))
        open(view(listOf(stopped)))
        model.onEvent(ChatEvent.SendAgain(stopped))
        assertEquals(listOf("post @Planner plan it  [nmcp_w]"), store.calls.filter { it.startsWith("post") })
    }

    @Test
    fun `run again makes a new run and opens it, and never posts the prompt`() {
        val run = AgentRun("r1", "au1", "Bug", RunStatus.FAILED, "Failed", "Planner", null, null, chat.id, 0, null, at)
        val told = post("m9", "Look at Bug", status = MessageStatus.FAILED)
            .copy(run = RunPage(run, "Triage", "Look at Bug", "", at, null))
        open(view(listOf(told)))
        val asked = mutableListOf<String>()
        model = AgentChatViewModel(store, live, chat.id, now = { at }, runAgain = {
            asked += it
            AppResult.Success(run.copy(id = "r2", status = RunStatus.QUEUED, chatId = null))
        })
        model.onEvent(ChatEvent.RunAgain(told, "r1"))
        assertEquals(listOf("r1"), asked)
        assertEquals("r2", model.state.value.newRun?.id)
        assertTrue(store.calls.none { it.startsWith("post") })
        model.onEvent(ChatEvent.RunOpened)
        assertNull(model.state.value.newRun)
    }

    @Test
    fun `a live answer shows the tool call it waits on until an event clears it`() {
        val ask = ToolAsk("k1", "Run npm test", "npm test")
        fun event(part: Int, asking: ToolAsk?) =
            LiveEvent.AgentProgress("a1", "t1", chat.id, "", "", emptyList(), 0, part, false, 0, asking)
        val waiting = LiveAnswer("a1", "t1", "", "", emptyList(), 0, at).plus(event(1, ask))!!
        assertEquals(ask, waiting.asking)
        assertNull(waiting.plus(event(2, null))!!.asking)
    }

    @Test
    fun `stop and send now names the queued message it sends`() {
        open(view(emptyList(), queued = listOf(queued)))
        model.onEvent(ChatEvent.SendNow)
        assertEquals(listOf("send now"), store.calls)
        val notice = model.state.value.notice!!
        assertEquals(ChatNotice.Kind.SENT_NOW, notice.kind)
        assertEquals(listOf("Also check the tests"), notice.words)
    }

    @Test
    fun `switching to Auto with messages waiting asks first`() {
        open(view(listOf(heldPost)))
        model.onEvent(ChatEvent.SetMode(ChatMode.AUTO))
        assertEquals(1, model.state.value.askSendWaiting)
        assertEquals(emptyList<String>(), store.calls)
        model.onEvent(ChatEvent.ConfirmMode(sendWaiting = true))
        assertEquals(listOf("mode AUTO true"), store.calls)
        assertNull(model.state.value.askSendWaiting)
    }

    private var parts = 1

    private fun progress(
        text: String,
        steps: List<TurnStep> = emptyList(),
        done: Boolean = false,
        part: Int = if (done) parts else ++parts
    ) = LiveEvent.AgentProgress("a1", "t1", chat.id, text, "", steps, 0, part, done)
}
