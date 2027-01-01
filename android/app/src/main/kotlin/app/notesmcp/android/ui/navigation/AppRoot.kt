package app.notesmcp.android.ui.navigation

import androidx.activity.compose.BackHandler
import androidx.activity.compose.PredictiveBackHandler
import androidx.compose.animation.AnimatedContent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.State
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.SaveableStateHolder
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import app.notesmcp.android.R
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.di.AccountContainer
import app.notesmcp.android.di.AppContainer
import app.notesmcp.android.di.SharedDraft
import app.notesmcp.android.di.connectFactory
import app.notesmcp.android.domain.format.Names
import app.notesmcp.android.domain.model.Account
import app.notesmcp.android.domain.model.JumpTarget
import app.notesmcp.android.domain.quickadd.AddedItem
import app.notesmcp.android.ui.common.DiscardDialog
import app.notesmcp.android.ui.common.ListSteps
import app.notesmcp.android.ui.common.LocalListSteps
import app.notesmcp.android.ui.common.OpenedList
import app.notesmcp.android.ui.common.QuickAddLauncher
import app.notesmcp.android.ui.common.WhileVisible
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.connect.ConnectRoute
import app.notesmcp.android.ui.feature.connect.ConnectUiEvent
import app.notesmcp.android.ui.feature.connect.ConnectViewModel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch

/** The open account, or Connect over it while another account is being added. */
@Composable
fun AppRoot(phone: AppContainer, modifier: Modifier = Modifier) {
    val shown by phone.accounts.onScreen.collectAsStateWithLifecycle()
    val stores: RootStores = viewModel(factory = viewModelFactory { initializer { RootStores() } })
    // Each account comes back to the screen it was left on.
    val lastScreens = rememberSaveableStateHolder()
    val listed by phone.accounts.list.collectAsStateWithLifecycle()
    LaunchedEffect(listed.accounts) { stores.keepOnly(listed.accounts.map { it.id }.toSet()) }
    val adding = shown.adding
    if (adding != null) {
        val stop = phone.accounts::stopAdding
        BackHandler(onBack = stop)
        key(adding.id) { Connect(adding, stores, current = null, onCancel = stop, modifier, adding = true) }
    } else {
        key(shown.open.id) { AccountRoot(shown.open, stores, lastScreens, modifier) }
    }
}

/**
 * Chooses between a blank frame (key store still opening), Connect (signed out, or the key was rejected and the
 * user chose to sign in again) and the app shell with its screens.
 */
@Composable
private fun AccountRoot(
    container: AccountContainer,
    stores: RootStores,
    lastScreens: SaveableStateHolder,
    modifier: Modifier
) {
    val phone = container.phone
    val ready by container.ready.collectAsStateWithLifecycle()
    val account by produceAccount(container, ready)
    val current = account
    if (!ready) return Blank(modifier) // before anything below opens the key store, which is slow
    val leaving by container.signOut.leaving.collectAsStateWithLifecycle()
    val saved by phone.accounts.list.collectAsStateWithLifecycle()
    // Signed out of one of several: the next one opens in a moment, so Connect does not flash by.
    if (leaving && saved.accounts.size > 1) return Blank(modifier)
    val keyRejected by container.sessionRepository.keyRejected.collectAsStateWithLifecycle()
    var signingInAgain by rememberSaveable { mutableStateOf(false) }
    LaunchedEffect(keyRejected) { if (!keyRejected) signingInAgain = false }

    if (current == null || signingInAgain) {
        // Back to the saved copies, and from there to the other accounts, without signing in.
        val toCopies = { signingInAgain = false }
        val cancel = if (current == null) toAnother(phone, container.id) else toCopies
        BackHandler(enabled = cancel != null) { cancel?.invoke() }
        Connect(container, stores, current, cancel, modifier)
        return
    }
    val connectLink by phone.connectLink.collectAsStateWithLifecycle()
    // A connect link adds its server as another account; Connect fills it in and waits for the person's tap.
    LaunchedEffect(connectLink) {
        if (connectLink == null) return@LaunchedEffect
        if (phone.accounts.list.value.canAdd) phone.accounts.startAdding() else phone.connectLink.value = null
    }
    val scope = accountScope(current)
    // A palette picked on the web shows each time the app comes to the front; offline, the phone keeps its copy.
    WhileVisible(scope) {
        container.appearance.refresh()
        container.phoneTabs.refresh()
    }
    ProvideViewModels(stores.storeFor(RootView.Shell(container.id, scope)), "root:session:${container.id}") {
        lastScreens.SaveableStateProvider("${container.id}:$scope") {
            Shell(container, current, keyRejected, onSignIn = { signingInAgain = true }, modifier)
        }
    }
}

/** Out of the Connect screen of an account whose key this phone lost: another account; null when there is none. */
private fun toAnother(phone: AppContainer, id: String): (() -> Unit)? =
    phone.accounts.list.value.accounts.firstOrNull {
        it.id != id
    }?.let { other -> { phone.accounts.switchTo(other.id) } }

@Composable
private fun Blank(modifier: Modifier) {
    Box(modifier.fillMaxSize().background(AppTheme.colors.bg))
}

/** The signed-in account once the key store is open; reading it earlier would read the disk on this thread. */
@Composable
internal fun produceAccount(container: AccountContainer, ready: Boolean): State<Account?> =
    remember(container, ready) { if (ready) container.sessionRepository.account else MutableStateFlow(null) }
        .collectAsStateWithLifecycle()

/** Connect for [container]: a first sign-in, again for a rejected key ([current]), or another account. */
@Composable
private fun Connect(
    container: AccountContainer,
    stores: RootStores,
    current: Account?,
    onCancel: (() -> Unit)?,
    modifier: Modifier,
    adding: Boolean = false
) {
    val ready by container.ready.collectAsStateWithLifecycle()
    if (!ready) return Blank(modifier)
    val connectLink by container.phone.connectLink.collectAsStateWithLifecycle()
    val view = RootView.Connect(container.id, signedIn = current != null || adding)
    ProvideViewModels(stores.storeFor(view), "root:connect:${container.id}") {
        val connect: ConnectViewModel = viewModel(
            key = "connect:${container.id}:${current?.serverUrl}",
            factory = container.connectFactory(current?.serverUrl.orEmpty())
        )
        LaunchedEffect(connectLink) {
            connectLink?.let { connect.onEvent(ConnectUiEvent.Prefill(it.address, it.key)) }
            container.phone.connectLink.value = null
        }
        val keyLeftWorking by container.signOut.keyLeftWorking.collectAsStateWithLifecycle()
        val title = if (adding) R.string.accounts_add else R.string.connect_title
        ConnectRoute(connect, modifier, keyLeftWorking, title, onCancel)
    }
}

/** One signed-in key on one server; its screens' view models are keyed by it. */
internal fun accountScope(account: Account): String = "${account.serverUrl}:${account.prefix}"

@Composable
private fun Shell(
    container: AccountContainer,
    account: Account,
    keyRejected: Boolean,
    onSignIn: () -> Unit,
    modifier: Modifier
) {
    var destination by rememberSaveable { mutableStateOf(Destination.TODAY) }
    var stackText by rememberSaveable { mutableStateOf("") }
    // The rows of the list the open item or record came from, one id per line.
    var openedText by rememberSaveable { mutableStateOf("") }
    val opening = remember { ListOpening() }
    val unsaved = rememberSaveable(saver = UnsavedForms.Saver) { UnsavedForms() }

    var pendingText by remember { mutableStateOf<String?>(null) }
    // The page whose [[Title]] link opened Search, so Back returns to it.
    var beforeSearch by rememberSaveable(stateSaver = PageMove.Saver) { mutableStateOf(null) }

    fun make(move: PageMove) {
        val here = PageMove(BackStack.decode(stackText), destination, openedText)
        beforeSearch = move.backFromSearch(here, beforeSearch)
        stackText = BackStack.encode(move.pages)
        move.destination?.let { destination = it }
        move.opened?.let { openedText = it }
        move.text?.let { pendingText = it }
    }

    /** Makes [move], asking first when that would close a form with typed values. */
    fun go(move: PageMove) = unsaved.leave(BackStack.decode(stackText), move, ::make)
    var quickAddOpen by rememberSaveable { mutableStateOf(false) }
    var quickAddAsTask by rememberSaveable { mutableStateOf<Boolean?>(null) }
    var quickAddProject by rememberSaveable { mutableStateOf<String?>(null) }
    var added by remember { mutableStateOf<AddedItem?>(null) }
    val addScope = rememberCoroutineScope()
    var undoError by remember { mutableStateOf<AppError?>(null) }
    val shared by container.phone.sharedText.collectAsStateWithLifecycle()
    LaunchedEffect(shared, account.canWrite) {
        val draft = shared?.takeIf { it.isFor(container.id) }
        if (opensQuickAdd(draft?.text, account.canWrite)) {
            quickAddOpen = true
        } else if (draft != null) {
            // A key that cannot write has nowhere to put the text, so it is dropped rather than left waiting.
            container.phone.sharedText.value = null
        }
    }
    val screenToOpen by container.phone.openScreen.collectAsStateWithLifecycle()
    // A launcher shortcut or the widget opens a main screen directly.
    LaunchedEffect(screenToOpen) {
        val screen = screenToOpen ?: return@LaunchedEffect
        go(PageMove(emptyList(), destinationNamed(screen)))
        container.phone.openScreen.value = null
    }
    val itemToOpen by container.phone.openItem.collectAsStateWithLifecycle()
    // A link or a reminder opens its item over Today, so Back lands on Today.
    LaunchedEffect(itemToOpen) {
        // A notification of another account waits for that one's shell, which opens in a moment.
        val item = itemToOpen?.takeIf { it.isFor(container.id) } ?: return@LaunchedEffect
        go(PageMove(listOf(DetailRoute.Item(item.id)), Destination.TODAY, opened = ""))
        container.phone.openItem.value = null
    }
    val chatToOpen by container.phone.openChat.collectAsStateWithLifecycle()
    // A chat's notification opens it over Agents, so Back lands on the chat list.
    LaunchedEffect(chatToOpen) {
        val chat = chatToOpen?.takeIf { it.isFor(container.id) } ?: return@LaunchedEffect
        go(PageMove(listOf(DetailRoute.AgentChat(chat.id)), Destination.AGENTS, opened = ""))
        container.phone.openChat.value = null
    }
    val runToOpen by container.phone.openRun.collectAsStateWithLifecycle()
    LaunchedEffect(runToOpen) {
        val run = runToOpen?.takeIf { it.isFor(container.id) } ?: return@LaunchedEffect
        go(PageMove(listOf(DetailRoute.AgentRun(run.id)), Destination.AGENTS, opened = ""))
        container.phone.openRun.value = null
    }
    val stack = BackStack.decode(stackText)
    val pages: PageStores = viewModel(key = "pages", factory = viewModelFactory { initializer { PageStores() } })
    var twoPaneShown by remember { mutableStateOf(false) }
    val counts by remember(container) {
        container.sync.counts.observe()
    }.collectAsStateWithLifecycle(initialValue = null)
    val inbox = remember(container) { container.readRepository.inboxTasks() }
    // The server's count moving means the Inbox list is behind: read it again, so list and badge agree.
    var seenCounts by remember { mutableStateOf<Int?>(null) }
    LaunchedEffect(counts?.inbox) {
        val now = counts?.inbox ?: return@LaunchedEffect
        // The first figures at launch are not a change; the screens read their own data when shown.
        if (seenCounts != null && seenCounts != now) inbox.refresh()
        seenCounts = now
    }
    val connection by container.connectivityMonitor.state.collectAsStateWithLifecycle()
    val apiMismatch by container.apiRevision.mismatch.collectAsStateWithLifecycle()
    val phoneTabs by container.phoneTabs.tabs.collectAsStateWithLifecycle()
    val chooseTabs: suspend (List<String>) -> AppResult<Unit> = { tabs -> container.phoneTabs.choose(tabs) }
    val sourceList = remember(container) { container.readRepository.sources() }
    val sources by remember(sourceList) { sourceList.observe() }.collectAsStateWithLifecycle(initialValue = null)
    // Read once per session so rows know whether a source tag tells anything apart.
    LaunchedEffect(sourceList) { sourceList.refresh() }

    fun open(route: DetailRoute) {
        val named = opening.take()
        if (BackStack.opensFromList(stack, route, twoPaneShown)) {
            openedText =
                named?.let { OpenedList.of(it).encode() }.orEmpty()
        }
        stackText = BackStack.encode(BackStack.push(stack, route, twoPaneShown))
    }

    /** Opened from the list pane: the page replaces the one beside it, and the list becomes the one to step through. */
    fun openBeside(depth: Int, route: DetailRoute) {
        val named = opening.take()?.let { OpenedList.of(it).encode() }.orEmpty()
        go(PageMove(BackStack.openBeside(stack, depth, route), opened = named))
    }

    fun step(id: String) {
        BackStack.step(stack, id)?.let { stackText = BackStack.encode(it) }
    }
    val opened = remember(openedText) { OpenedList.decode(openedText) }
    val listSteps = remember(opened, stackText) { ListSteps(opening::hold, opened::around, ::step) }

    fun back() {
        stackText = BackStack.encode(BackStack.pop(stack))
    }

    /** Opens a main screen, handing it [text] (a tag filter, a query) when there is some. */
    fun select(target: Destination, text: String? = null) =
        go(PageMove(emptyList(), target, text = text))

    fun jump(target: JumpTarget) = when (target) {
        is JumpTarget.Item -> open(DetailRoute.Item(target.id))
        is JumpTarget.Project -> open(DetailRoute.Project(target.id))
        is JumpTarget.Record -> open(DetailRoute.Record(target.id))
        is JumpTarget.Tag -> select(Destination.TASKS, "#${target.name}")
        is JumpTarget.Screen -> destinationAt(target.path)?.let { select(it) } ?: Unit
    }

    // With no page open, Back on any screen but Today goes to Today; a screen's own Back (a selection, an open
    // filter) is registered later and so runs first.
    val backTo = Destination.backFrom(destination).takeIf { stack.isEmpty() }
    BackHandler(enabled = backTo != null) { beforeSearch?.let(::go) ?: backTo?.let { select(it) } }
    var predictiveProgress by remember { mutableFloatStateOf(0f) }
    PredictiveBackHandler(enabled = stack.isNotEmpty()) { gesture ->
        try {
            gesture.collect { predictiveProgress = backProgress(it.progress) }
            back()
        } finally {
            predictiveProgress = 0f
        }
    }

    val openQuickAdd: QuickAddLauncher? = if (account.canWrite && !quickAddOpen) {
        QuickAddLauncher { asTask, projectId, text ->
            quickAddAsTask = asTask
            quickAddProject = projectId
            // Handed to the sheet the way text shared from another app is, so date and tag words still apply.
            if (text != null) container.phone.sharedText.value = SharedDraft(text)
            quickAddOpen = true
        }
    } else {
        null
    }
    ShellLocals(
        container,
        account,
        sources = sources?.value,
        openQuickAdd = openQuickAdd,
        openSearch = { select(Destination.SEARCH) }.takeIf { destination != Destination.SEARCH },
        onOpen = ::open,
        onSearchFor = { text -> select(Destination.SEARCH, text) }
    ) {
        AppShell(
            state = ShellState(
                destination,
                counts,
                connection,
                keyRejected,
                account.canAdmin,
                phoneTabs,
                apiMismatch
            ),
            // Offline or with a view-only key the bar cannot change, so holding it does nothing.
            chooseTabs = chooseTabs.takeIf { connection == ConnectionState.ONLINE && account.canWrite },
            onSelect = { select(it) },
            onOpenProject = { open(DetailRoute.Project(it)) },
            onSignIn = onSignIn,
            modifier = modifier,
            onQuickAdd = openQuickAdd?.takeIf { Destination.showsAddButton(destination, stack.lastOrNull()) }
                ?.let { add -> { addFrom(add, destination, stack.lastOrNull(), ::open) } },
            addLabel = addLabel(stack.lastOrNull()),
            accounts = accountSwitch(container.phone)
        ) {
            val scope = accountScope(account)
            val reduced = AppTheme.reduceMotion
            val saveable = rememberSaveableStateHolder()
            val routes = rememberRouteStates(saveable, pages)
            LaunchedEffect(stackText, beforeSearch) {
                delay(PURGE_STATE_DELAY_MS)
                routes.keepOnly(BackStack.decode(stackText), beforeSearch?.pages.orEmpty())
            }
            CompositionLocalProvider(LocalListSteps provides listSteps) {
                BoxWithConstraints(Modifier.fillMaxSize()) {
                    val split = TwoPane.split(destination, stack, maxWidth)
                    SideEffect { twoPaneShown = split != null }
                    if (split != null) {
                        val besideList: (DetailRoute) -> Unit = { openBeside(split.listDepth, it) }

                        // One function draws a route in either pane, so a page that changes pane is the same page.
                        fun page(depth: Int, route: DetailRoute, inList: Boolean) =
                            TwoPaneSlot(routes.keyOf(depth, route)) {
                                routes.Slot(depth, route) {
                                    DetailScreen(
                                        container,
                                        scope,
                                        route,
                                        onBack = if (inList) ({ go(PageMove(emptyList())) }) else ::back,
                                        onOpen = if (inList) besideList else ::open,
                                        onAdded = { item -> added = item },
                                        onUnsaved = { unsaved.mark(route, it) },
                                        onJump = ::jump
                                    )
                                }
                            }
                        TwoPaneLayout(
                            hint = TwoPane.hint(destination, split),
                            openItem = split.openId,
                            list = split.list?.let { page(split.listDepth, it, inList = true) }
                                ?: TwoPaneSlot("top:${destination.name}") {
                                    TopLevelScreen(
                                        container = container,
                                        account = account,
                                        scope = scope,
                                        destination = destination,
                                        pendingText = pendingText,
                                        onPendingTextApplied = { pendingText = null },
                                        onOpen = besideList,
                                        onJump = ::jump
                                    )
                                },
                            detail = split.detail?.let { page(stack.size, it, inList = false) }
                        )
                    } else {
                        AnimatedContent(
                            targetState = NavState(stack.size, stack.lastOrNull()),
                            modifier = Modifier.fillMaxSize().graphicsLayer {
                                val shown = predictiveProgress
                                translationX = shown * size.width * PREDICTIVE_BACK_SHIFT
                                val scale = 1f - shown * (1f - PREDICTIVE_BACK_SCALE)
                                scaleX = scale
                                scaleY = scale
                            },
                            transitionSpec = { screenTransition(initialState.depth, targetState.depth, reduced) },
                            label = "screen"
                        ) { shown ->
                            val detail = shown.route
                            if (detail != null) {
                                routes.Slot(shown.depth, detail) {
                                    DetailScreen(
                                        container,
                                        scope,
                                        detail,
                                        onBack = ::back,
                                        onOpen = ::open,
                                        onAdded = { item -> added = item },
                                        onUnsaved = { unsaved.mark(detail, it) },
                                        onJump = ::jump
                                    )
                                }
                            } else {
                                TopLevelHost(destination, reduced, saveable) { top ->
                                    TopLevelScreen(
                                        container = container,
                                        account = account,
                                        scope = scope,
                                        destination = top,
                                        pendingText = pendingText,
                                        onPendingTextApplied = { pendingText = null },
                                        onOpen = ::open,
                                        onJump = ::jump
                                    )
                                }
                            }
                        }
                    }
                }
            }
            // Quick add's view model lives in a store of its own, cleared after a save or an empty close, so the next
            // one starts empty; closed with words typed, it is kept and the next open shows them.
            ProvideViewModels(pages.storeFor(QUICK_ADD_STORE), QUICK_ADD_STORE) {
                QuickAdd(
                    container,
                    scope,
                    quickAddOpen,
                    QuickAddOpening(quickAddAsTask, quickAddProject),
                    onSaved = { added = it }
                ) { keepDraft ->
                    quickAddOpen = false
                    quickAddAsTask = null
                    quickAddProject = null
                    if (!keepDraft) pages.clear(QUICK_ADD_STORE)
                    container.phone.sharedText.value = null
                }
            }
            AddedToast(added, onUndo = { item ->
                addScope.launch { undoAdded(container, item).errorOrNull()?.let { undoError = it } }
            }) {
                added = null
            }
            UndoFailedToast(undoError) { undoError = null }
            KeyStillWorksToast(container.phone)
            RecordSavedToast(container.recordsModule.notice) { open(DetailRoute.Record(it)) }
            if (unsaved.waiting != null) DiscardDialog(onDiscard = { unsaved.discard(::make) }, onKeep = unsaved::stay)
        }
    }
}

/** The rows a list names as one of them opens, read once by the open that follows. */
private class ListOpening {
    private var ids: List<String>? = null

    fun hold(rows: List<String>) {
        ids = rows
    }

    fun take(): List<String>? = ids.also { ids = null }
}

/** Text shared into the app opens quick add only when the key may create things. */
internal fun opensQuickAdd(shared: String?, canWrite: Boolean): Boolean = shared != null && canWrite

private const val PURGE_STATE_DELAY_MS = 600L
private const val QUICK_ADD_STORE = "quick-add"

/** The + button: a record on a record type's list, a task on a project's page, else the kind the screen lists. */
private fun addFrom(
    add: QuickAddLauncher,
    destination: Destination,
    detail: DetailRoute?,
    open: (DetailRoute) -> Unit
) {
    val project = Destination.addsToProject(detail)
    when {
        detail is DetailRoute.RecordType -> open(DetailRoute.RecordForm(detail.projectId, detail.typeName, null))
        project != null -> add.open(asTask = true, projectId = project)
        else -> add.open(Destination.addsAsTask(destination))
    }
}

/** What a wider + button says it adds ("Add task", "Add job"); null where the round + is enough. */
@Composable
private fun addLabel(detail: DetailRoute?): String? = when {
    detail is DetailRoute.RecordType ->
        stringResource(R.string.record_add_type, Names.midSentence(Names.human(detail.typeName)))
    Destination.addsToProject(detail) != null -> stringResource(R.string.project_add_task)
    else -> null
}
