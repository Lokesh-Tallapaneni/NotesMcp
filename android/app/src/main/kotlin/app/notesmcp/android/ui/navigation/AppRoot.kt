package app.notesmcp.android.ui.navigation

import androidx.activity.compose.PredictiveBackHandler
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.ContentTransform
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.SaveableStateHolder
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import app.notesmcp.android.R
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.data.outbox.CaptureUndo
import app.notesmcp.android.data.outbox.isLocalRef
import app.notesmcp.android.data.repository.Resource
import app.notesmcp.android.data.repository.asResource
import app.notesmcp.android.data.repository.mapValue
import app.notesmcp.android.data.repository.withQueuedChanges
import app.notesmcp.android.di.AppContainer
import app.notesmcp.android.di.attachmentFactory
import app.notesmcp.android.di.batchActionsFactory
import app.notesmcp.android.di.catalogActionsFactory
import app.notesmcp.android.di.connectFactory
import app.notesmcp.android.di.inboxActionsFactory
import app.notesmcp.android.di.itemActionsFactory
import app.notesmcp.android.di.localSettingsFactory
import app.notesmcp.android.di.queueFactory
import app.notesmcp.android.di.quickAddFactory
import app.notesmcp.android.di.recordFormFactory
import app.notesmcp.android.di.resourceFactory
import app.notesmcp.android.di.searchFactory
import app.notesmcp.android.di.searchScreenFactory
import app.notesmcp.android.di.settingsFactory
import app.notesmcp.android.di.tasksFactory
import app.notesmcp.android.di.todayFactory
import app.notesmcp.android.di.treeFactory
import app.notesmcp.android.domain.format.WikiLinks
import app.notesmcp.android.domain.model.Account
import app.notesmcp.android.domain.model.InboxContent
import app.notesmcp.android.domain.model.InboxTab
import app.notesmcp.android.domain.model.ItemAttachment
import app.notesmcp.android.domain.model.JumpTarget
import app.notesmcp.android.domain.model.NavCounts
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.domain.model.RecordNotice
import app.notesmcp.android.domain.model.SourceSummary
import app.notesmcp.android.domain.quickadd.AddedItem
import app.notesmcp.android.domain.quickadd.AddedPlace
import app.notesmcp.android.domain.search.RecentSearches
import app.notesmcp.android.domain.task.UpcomingGroups
import app.notesmcp.android.domain.time.ServerDay
import app.notesmcp.android.ui.common.LocalAttachmentLinks
import app.notesmcp.android.ui.common.LocalNoteImages
import app.notesmcp.android.ui.common.LocalOpenSearch
import app.notesmcp.android.ui.common.LocalQuickAdd
import app.notesmcp.android.ui.common.LocalRecentAssignees
import app.notesmcp.android.ui.common.LocalRecentProjects
import app.notesmcp.android.ui.common.LocalServerZone
import app.notesmcp.android.ui.common.LocalSwipeConfig
import app.notesmcp.android.ui.common.LocalWikiLinks
import app.notesmcp.android.ui.common.NoteImageLoader
import app.notesmcp.android.ui.common.RecentProjects
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SwipeConfig
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.designsystem.components.LocalSourceCount
import app.notesmcp.android.ui.designsystem.components.LocalSources
import app.notesmcp.android.ui.designsystem.components.LocalToastClearance
import app.notesmcp.android.ui.designsystem.components.SourceLabel
import app.notesmcp.android.ui.designsystem.components.ToastClearance
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import app.notesmcp.android.ui.feature.attachment.AttachmentRoute
import app.notesmcp.android.ui.feature.attachment.decodeImage
import app.notesmcp.android.ui.feature.connect.ConnectRoute
import app.notesmcp.android.ui.feature.connect.ConnectUiEvent
import app.notesmcp.android.ui.feature.connect.ConnectViewModel
import app.notesmcp.android.ui.feature.inbox.InboxRoute
import app.notesmcp.android.ui.feature.insights.InsightsRoute
import app.notesmcp.android.ui.feature.item.ClockContext
import app.notesmcp.android.ui.feature.item.ItemRoute
import app.notesmcp.android.ui.feature.lists.ActivityRoute
import app.notesmcp.android.ui.feature.lists.AgentsRoute
import app.notesmcp.android.ui.feature.lists.ArchiveRoute
import app.notesmcp.android.ui.feature.lists.SourcesRoute
import app.notesmcp.android.ui.feature.lists.TagsRoute
import app.notesmcp.android.ui.feature.map.MapClusterRoute
import app.notesmcp.android.ui.feature.map.MapRoute
import app.notesmcp.android.ui.feature.map.PagedTreeRoute
import app.notesmcp.android.ui.feature.notes.NotesRoute
import app.notesmcp.android.ui.feature.projects.ProjectRoute
import app.notesmcp.android.ui.feature.projects.ProjectsRoute
import app.notesmcp.android.ui.feature.queue.PendingItemRoute
import app.notesmcp.android.ui.feature.queue.QueueRoute
import app.notesmcp.android.ui.feature.quickadd.QuickAddEvent
import app.notesmcp.android.ui.feature.quickadd.QuickAddSheet
import app.notesmcp.android.ui.feature.quickadd.QuickAddViewModel
import app.notesmcp.android.ui.feature.records.RecordFormRoute
import app.notesmcp.android.ui.feature.records.RecordRoute
import app.notesmcp.android.ui.feature.records.RecordTypeRoute
import app.notesmcp.android.ui.feature.records.RecordsRoute
import app.notesmcp.android.ui.feature.search.SearchRoute
import app.notesmcp.android.ui.feature.search.SearchViewModel
import app.notesmcp.android.ui.feature.settings.LocalSettingsViewModel
import app.notesmcp.android.ui.feature.settings.MyName
import app.notesmcp.android.ui.feature.settings.SettingsRoute
import app.notesmcp.android.ui.feature.settings.SettingsViewModel
import app.notesmcp.android.ui.feature.tasks.TasksRoute
import app.notesmcp.android.ui.feature.tasks.TasksViewModel
import app.notesmcp.android.ui.feature.today.TodayRoute
import app.notesmcp.android.ui.feature.today.TodayViewModel
import app.notesmcp.android.ui.feature.upcoming.UpcomingRoute
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * Chooses between a blank frame (key store still opening), Connect (signed out, or the key was rejected and the
 * user chose to sign in again) and the app shell with its screens.
 */
@Composable
fun AppRoot(container: AppContainer, modifier: Modifier = Modifier) {
    val ready by container.ready.collectAsStateWithLifecycle()
    if (!ready) {
        Box(modifier.fillMaxSize().background(AppTheme.colors.bg))
        return
    }
    val account by container.sessionRepository.account.collectAsStateWithLifecycle()
    val keyRejected by container.sessionRepository.keyRejected.collectAsStateWithLifecycle()
    var signingInAgain by rememberSaveable { mutableStateOf(false) }
    LaunchedEffect(keyRejected) { if (!keyRejected) signingInAgain = false }

    val current = account
    val connectLink by container.connectLink.collectAsStateWithLifecycle()
    if (current == null || signingInAgain) {
        val connect: ConnectViewModel = viewModel(
            key = "connect:${current?.serverUrl}",
            factory = container.connectFactory(current?.serverUrl.orEmpty())
        )
        LaunchedEffect(connectLink) {
            connectLink?.let { connect.onEvent(ConnectUiEvent.Prefill(it.address, it.key)) }
            container.connectLink.value = null
        }
        ConnectRoute(connect, modifier)
    } else {
        // Signed in, a connect link is dropped: another server is reached by signing out first, never by a link.
        LaunchedEffect(connectLink) { container.connectLink.value = null }
        Shell(container, current, keyRejected, onSignIn = { signingInAgain = true }, modifier)
    }
}

private val PATH_TO_DESTINATION = Destination.entries.associateBy { "/" + it.name.lowercase() }

@Composable
private fun Shell(
    container: AppContainer,
    account: Account,
    keyRejected: Boolean,
    onSignIn: () -> Unit,
    modifier: Modifier
) {
    var destination by rememberSaveable { mutableStateOf(Destination.TODAY) }
    var stackText by rememberSaveable { mutableStateOf("") }
    var pendingText by remember { mutableStateOf<String?>(null) }
    var quickAddOpen by rememberSaveable { mutableStateOf(false) }
    var quickAddSession by rememberSaveable { mutableStateOf(0) }
    var added by remember { mutableStateOf<AddedItem?>(null) }
    val addScope = rememberCoroutineScope()
    var undoError by remember { mutableStateOf<AppError?>(null) }
    val shared by container.sharedText.collectAsStateWithLifecycle()
    LaunchedEffect(shared, account.canWrite) {
        if (opensQuickAdd(shared, account.canWrite)) {
            quickAddOpen = true
        } else if (shared != null) {
            // A key that cannot write has nowhere to put the text, so it is dropped rather than left waiting.
            container.sharedText.value = null
        }
    }
    val screenToOpen by container.openScreen.collectAsStateWithLifecycle()
    // A launcher shortcut or the widget opens a main screen directly.
    LaunchedEffect(screenToOpen) {
        val screen = screenToOpen ?: return@LaunchedEffect
        stackText = ""
        destination = Destination.entries.firstOrNull { it.name.equals(screen, ignoreCase = true) } ?: Destination.TODAY
        container.openScreen.value = null
    }
    val itemToOpen by container.openItem.collectAsStateWithLifecycle()
    // A link or a reminder opens its item over Today, so Back lands on Today.
    LaunchedEffect(itemToOpen) {
        val id = itemToOpen ?: return@LaunchedEffect
        destination = Destination.TODAY
        stackText = DetailRoute.Item(id).encode()
        container.openItem.value = null
    }
    val stack = stackText.lines().mapNotNull(DetailRoute::decode)
    var twoPaneShown by remember { mutableStateOf(false) }
    val counts by container.countsRepository.observe().collectAsStateWithLifecycle(initialValue = null)
    val inbox = remember(container) { container.readRepository.inboxContent(container.todayRepository.asResource()) }
    val inboxList by inbox.observe().collectAsStateWithLifecycle(initialValue = null)
    // The server's count moving means the list is behind: read it again, so the badge (from the list) follows.
    var seenCounts by remember { mutableStateOf<Pair<Int, Int>?>(null) }
    LaunchedEffect(counts?.inbox, counts?.sourcesAttention) {
        val now = counts?.let { it.inbox to it.sourcesAttention } ?: return@LaunchedEffect
        // The first figures at launch are not a change; the screens read their own data when shown.
        if (seenCounts != null && seenCounts != now) inbox.refresh()
        seenCounts = now
    }
    val connection by container.connectivityMonitor.state.collectAsStateWithLifecycle()
    val sourceList = remember(container) { container.readRepository.sources() }
    val sources by sourceList.observe().collectAsStateWithLifecycle(initialValue = null)
    // Read once per session so rows know whether a source tag tells anything apart.
    LaunchedEffect(sourceList) { sourceList.refresh() }

    fun open(route: DetailRoute) {
        // Beside the list, another item replaces the open one instead of stacking up behind it.
        val replace = twoPaneShown && route is DetailRoute.Item && stack.all { it is DetailRoute.Item }
        stackText = if (replace) route.encode() else (stack.map { it.encode() } + route.encode()).joinToString("\n")
    }

    fun select(target: Destination) {
        stackText = ""
        destination = target
    }

    fun jump(target: JumpTarget) = when (target) {
        is JumpTarget.Item -> open(DetailRoute.Item(target.id))
        is JumpTarget.Project -> open(DetailRoute.Project(target.id))
        is JumpTarget.Record -> open(DetailRoute.Record(target.id))
        is JumpTarget.Tag -> {
            pendingText = "#${target.name}"
            select(Destination.TASKS)
        }
        is JumpTarget.Screen -> PATH_TO_DESTINATION[target.path]?.let(::select) ?: Unit
    }

    var predictiveProgress by remember { mutableFloatStateOf(0f) }
    PredictiveBackHandler(enabled = stack.isNotEmpty()) { gesture ->
        try {
            gesture.collect { predictiveProgress = backProgress(it.progress) }
            stackText = stack.dropLast(1).joinToString("\n") { it.encode() }
        } finally {
            predictiveProgress = 0f
        }
    }

    val openQuickAdd: (() -> Unit)? = if (account.canWrite && !quickAddOpen) ({ quickAddOpen = true }) else null
    val savedNotes = rememberNotes(container)
    val recentAssignees = rememberAssignees(container)
    val recentProjects by container.settings.recentProjects.collectAsStateWithLifecycle()
    val swipeStart by container.settings.swipeStart.collectAsStateWithLifecycle()
    val swipeEnd by container.settings.swipeEnd.collectAsStateWithLifecycle()
    val noteImages = remember(container) {
        NoteImageLoader { url ->
            (container.attachmentFiles.noteImage(url) as? AppResult.Success)?.let { file ->
                withContext(container.dispatchers.io) { decodeImage(file.value) }
            }
        }
    }
    CompositionLocalProvider(
        LocalQuickAdd provides openQuickAdd,
        LocalToastClearance provides remember { ToastClearance() },
        LocalOpenSearch provides { select(Destination.SEARCH) }.takeIf { destination != Destination.SEARCH },
        LocalServerZone provides ServerDay.zoneOf(account.serverTimezone),
        LocalSwipeConfig provides SwipeConfig(swipeStart, swipeEnd),
        LocalSourceCount provides enabledSourceCount(sources?.value),
        LocalSources provides remember(sources?.value) { sourceLabels(sources?.value) },
        // [[Title]] opens the saved note of that title; a title not on the phone becomes a search for it.
        LocalWikiLinks provides { title ->
            WikiLinks.resolve(title, savedNotes)?.let { open(DetailRoute.Item(it)) } ?: run {
                pendingText = title
                select(Destination.SEARCH)
            }
        },
        LocalNoteImages provides noteImages,
        LocalAttachmentLinks provides { id, name -> open(DetailRoute.Attachment(id, name, "", 0)) },
        LocalRecentAssignees provides recentAssignees,
        LocalRecentProjects provides RecentProjects(recentProjects) { id ->
            container.settings.setRecentProjects(RecentSearches.add(container.settings.recentProjects.value, id))
        }
    ) {
        AppShell(
            state = ShellState(
                destination,
                inboxBadge(counts, inboxList?.value),
                connection,
                keyRejected
            ),
            onSelect = ::select,
            onSignIn = onSignIn,
            modifier = modifier,
            onQuickAdd = openQuickAdd.takeIf { Destination.showsAddButton(destination, stack.lastOrNull()) }
        ) {
            val scope = "${account.serverUrl}:${account.prefix}"
            val reduced = AppTheme.reduceMotion
            val saveable = rememberSaveableStateHolder()
            // A page's saved state (where its list was scrolled to, an open editor) is kept while another page is
            // open over it, and dropped once it is popped so reopening it starts fresh.
            val detailKeys = remember { mutableMapOf<String, Int>() }
            LaunchedEffect(stack.size) {
                delay(PURGE_STATE_DELAY_MS)
                detailKeys.filterValues { it > stack.size }.keys.toList().forEach {
                    detailKeys.remove(it)
                    saveable.removeState(it)
                }
            }
            BoxWithConstraints(Modifier.fillMaxSize()) {
                val paned = TwoPane.applies(destination, stack, maxWidth)
                SideEffect { twoPaneShown = paned }
                if (paned) {
                    val item = stack.firstOrNull() as? DetailRoute.Item
                    TwoPaneLayout(
                        destination,
                        item?.id,
                        list = {
                            TopLevelScreen(
                                container = container,
                                account = account,
                                scope = scope,
                                destination = destination,
                                pendingText = pendingText,
                                onPendingTextApplied = { pendingText = null },
                                onOpen = ::open,
                                onJump = ::jump
                            )
                        },
                        detail = {
                            item?.let {
                                DetailScreen(container, scope, it, onBack = { stackText = "" }, onOpen = ::open)
                            }
                        }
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
                            val key = "detail:${shown.depth}:${detail.encode()}"
                            detailKeys[key] = shown.depth
                            saveable.SaveableStateProvider(key) {
                                DetailScreen(container, scope, detail, onBack = {
                                    stackText = stack.dropLast(1).joinToString("\n") { it.encode() }
                                }, onOpen = ::open)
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
            QuickAdd(container, scope, quickAddSession, quickAddOpen, onSaved = { added = it }) {
                quickAddOpen = false
                quickAddSession++
                container.sharedText.value = null
            }
            AddedToast(added, quickAddSession, onUndo = { item ->
                addScope.launch { undoAdded(container, item).errorOrNull()?.let { undoError = it } }
            }) {
                added = null
            }
            UndoFailedToast(undoError) { undoError = null }
            RecordSavedToast(container.recordsModule.notice)
        }
    }
}

@Composable
private fun QuickAdd(
    container: AppContainer,
    scope: String,
    session: Int,
    visible: Boolean,
    onSaved: (AddedItem) -> Unit,
    onClose: () -> Unit
) {
    val shared by container.sharedText.collectAsStateWithLifecycle()
    val viewModel: QuickAddViewModel =
        viewModel(key = "quickadd:$scope:$session", factory = container.quickAddFactory())
    val projects by container.readRepository.projects().observe().collectAsStateWithLifecycle(initialValue = null)
    LaunchedEffect(projects) { projects?.let { viewModel.setProjects(it.value) } }
    // Handed over once, then cleared, so a rotation cannot add the same text twice to the draft.
    LaunchedEffect(shared, visible) {
        val text = shared ?: return@LaunchedEffect
        if (!visible) return@LaunchedEffect
        viewModel.onEvent(QuickAddEvent.Shared(text.take(MAX_SHARED_TEXT)))
        container.sharedText.value = null
    }
    QuickAddSheet(viewModel, visible, onClose, onSaved)
}

private const val MAX_SHARED_TEXT = 2000

/** The saved project list, for paths and pickers on pages that show one project or item. */
@Composable
private fun rememberAssignees(container: AppContainer): List<String> {
    val people = container.people
    val recent by remember(people) { people.recent() }.observe().collectAsStateWithLifecycle(initialValue = null)
    // My name and recent names are read once per session; Tasks and Settings follow the saved copies.
    LaunchedEffect(people) {
        people.me().refresh()
        people.recent().refresh()
    }
    return recent?.value.orEmpty()
}

@Composable
private fun rememberNotes(container: AppContainer): List<NoteSummary> {
    val resource = remember(container) { container.readRepository.notes() }
    val saved by resource.observe().collectAsStateWithLifecycle(initialValue = null)
    return saved?.value.orEmpty()
}

@Composable
private fun rememberProjects(container: AppContainer): List<ProjectSummary> {
    val resource = remember(container) { container.readRepository.projects() }
    val saved by resource.observe().collectAsStateWithLifecycle(initialValue = null)
    // Pickers and breadcrumbs read this list wherever they open, so it is read once per session, like sources.
    LaunchedEffect(resource) { resource.refresh() }
    return saved?.value.orEmpty()
}

/** Names what was captured and where it went ("Added to Inbox: Buy milk"), with Undo; offline it says not sent. */
@Composable
private fun AddedToast(item: AddedItem?, session: Int, onUndo: (AddedItem) -> Unit, onDone: () -> Unit) {
    val text = item?.let { addedText(it) }
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.BottomCenter) {
        ToastHost(
            message = item?.let { ToastMessage(session.toLong(), text.orEmpty(), undo = { onUndo(it) }) },
            onDismiss = { onDone() }
        )
    }
}

/** Says why a capture could not be taken back; the item stays where it is. */
@Composable
private fun UndoFailedToast(error: AppError?, onDone: () -> Unit) {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.BottomCenter) {
        ToastHost(message = error?.let { ToastMessage(UNDO_FAILED_TOAST_ID, it.message()) }, onDismiss = { onDone() })
    }
}

private const val UNDO_FAILED_TOAST_ID = -1L
private const val RECORD_SAVED_TOAST_ID = -2L

/** "Added Job: Backend" / "Saved Job: Backend": the page the form came back to says what was stored. */
@Composable
private fun RecordSavedToast(notice: MutableStateFlow<RecordNotice?>) {
    val saved by notice.collectAsStateWithLifecycle()
    val text = saved?.let {
        stringResource(if (it.edited) R.string.record_saved else R.string.record_added, it.typeName, it.title)
    }
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.BottomCenter) {
        ToastHost(
            message = text?.let { ToastMessage(RECORD_SAVED_TOAST_ID, it) },
            onDismiss = { notice.value = null }
        )
    }
}

@Composable
private fun addedText(item: AddedItem): String = when {
    item.offline -> stringResource(R.string.quick_add_added_offline, item.title)
    else -> when (val place = item.place) {
        is AddedPlace.InProject -> stringResource(R.string.quick_add_added_to, place.name, item.title)
        AddedPlace.Notes -> stringResource(R.string.quick_add_added_to, stringResource(R.string.nav_notes), item.title)
        AddedPlace.Inbox -> stringResource(R.string.quick_add_added_to, stringResource(R.string.nav_inbox), item.title)
        AddedPlace.Elsewhere -> stringResource(R.string.quick_add_added, item.title)
    }
}

/** Takes the capture back, whether it was queued, being sent or already on the server, as on the web. */
private suspend fun undoAdded(container: AppContainer, item: AddedItem): AppResult<Unit> =
    CaptureUndo(container.outboxRepository, container.itemEditor).undo(item.localRef)

/**
 * The Inbox badge counts the rows the Inbox list shows, so the two always agree. Until the list has been read
 * once there is nothing to count, and the server's figure stands in.
 */
internal fun inboxBadge(counts: NavCounts?, list: InboxContent?): NavCounts? =
    if (counts == null || list == null) counts else counts.copy(inbox = list.total)

/** Sources that are set up; one that is listed but not configured holds no items, so it is not counted. */
internal fun enabledSourceCount(sources: List<SourceSummary>?): Int = sources?.count { !it.unconfigured } ?: 0

/** Each source's registry title and tag, for rows to name it. */
internal fun sourceLabels(sources: List<SourceSummary>?): Map<String, SourceLabel> =
    sources.orEmpty().associate { it.name to SourceLabel(it.title, it.shortCode) }

/** Text shared into the app opens quick add only when the key may create things. */
internal fun opensQuickAdd(shared: String?, canWrite: Boolean): Boolean = shared != null && canWrite

@Composable
private fun DetailScreen(
    container: AppContainer,
    scope: String,
    route: DetailRoute,
    onBack: () -> Unit,
    onOpen: (DetailRoute) -> Unit
) {
    val reads = container.readRepository
    when (route) {
        DetailRoute.Queue -> QueueRoute(
            viewModel = viewModel(key = "queue:$scope", factory = container.queueFactory()),
            onBack = onBack
        )
        is DetailRoute.Item -> if (isLocalRef(route.id)) {
            PendingItemRoute(
                viewModel = viewModel(key = "queue:$scope", factory = container.queueFactory()),
                localRef = route.id,
                onBack = onBack
            )
        } else {
            ItemRoute(
                viewModel = resourceModel(
                    "item:${route.id}",
                    scope,
                    container,
                    reads.item(route.id).withQueuedChanges(container.queuedChanges)
                ),
                actions = viewModel(
                    key = "item-actions:$scope:${route.id}",
                    factory = container.itemActionsFactory(route.id)
                ),
                history = resourceModel("history:${route.id}", scope, container, reads.itemHistory(route.id)),
                projects = resourceModel("projects", scope, container, reads.projects()),
                comments = resourceModel("comments:${route.id}", scope, container, reads.itemComments(route.id)),
                attachments = resourceModel(
                    "attachments:${route.id}",
                    scope,
                    container,
                    reads.itemAttachments(route.id)
                ),
                search = viewModel(key = "picker:$scope:${route.id}", factory = container.searchFactory()),
                clock = { container.serverClock() },
                onBack = onBack,
                onOpenItem = { onOpen(DetailRoute.Item(it)) },
                onOpenProject = { onOpen(DetailRoute.Project(it)) },
                onOpenAttachment = { onOpen(DetailRoute.Attachment(it.id, it.name, it.mimeType, it.sizeBytes)) }
            )
        }
        is DetailRoute.Attachment -> {
            val file = ItemAttachment(route.id, route.name, route.sizeBytes, route.mimeType)
            AttachmentRoute(
                viewModel(key = "attachment:$scope:${route.id}", factory = container.attachmentFactory(file)),
                container.dispatchers.default,
                onBack
            )
        }
        is DetailRoute.MapCluster -> MapClusterRoute(
            resourceModel("map:${route.projectId}", scope, container, container.maps.cluster(route.projectId)),
            route.title,
            homeProject = route.projectId,
            onOpen = { onOpen(DetailRoute.Item(it)) },
            onBack = onBack
        )
        is DetailRoute.RecordType -> RecordTypeRoute(
            resourceModel(
                "records:${route.projectId}:${route.typeName}",
                scope,
                container,
                container.records.rows(route.projectId, route.typeName)
            ),
            title = route.typeName,
            onBack = onBack,
            onOpenRecord = { onOpen(DetailRoute.Record(it)) },
            onAdd = { onOpen(DetailRoute.RecordForm(route.projectId, route.typeName, null)) }
        )
        is DetailRoute.Record -> RecordRoute(
            resourceModel("record:${route.id}", scope, container, container.records.record(route.id)),
            onBack = onBack,
            onOpenRecord = { onOpen(DetailRoute.Record(it)) },
            onOpenItem = { onOpen(DetailRoute.Item(it)) },
            onEdit = { onOpen(DetailRoute.RecordForm(it.projectId, it.typeName, it.id)) }
        )
        is DetailRoute.RecordForm -> RecordFormRoute(
            viewModel = viewModel(
                key = "record-form:$scope:${route.projectId}:${route.typeName}:${route.recordId}",
                factory = container.recordFormFactory(route.projectId, route.typeName, route.recordId)
            ),
            typeName = route.typeName,
            onBack = onBack,
            onSaved = { saved, edited ->
                container.recordsModule.notice.value = RecordNotice(route.typeName, saved.title, edited)
                onBack()
            }
        )
        is DetailRoute.Project -> ProjectRoute(
            catalog = viewModel(key = "catalog:$scope", factory = container.catalogActionsFactory()),
            projects = rememberProjects(container),
            viewModel = resourceModel("project:${route.id}", scope, container, reads.project(route.id)),
            onBack = onBack,
            onOpenItem = { onOpen(DetailRoute.Item(it)) }
        )
    }
}

@Composable
private fun TopLevelScreen(
    container: AppContainer,
    account: Account,
    scope: String,
    destination: Destination,
    /** Text handed to the screen being opened: a tag filter for Tasks, a query for Search. */
    pendingText: String?,
    onPendingTextApplied: () -> Unit,
    onOpen: (DetailRoute) -> Unit,
    onJump: (JumpTarget) -> Unit
) {
    val openItem: (String) -> Unit = { onOpen(DetailRoute.Item(it)) }
    val reads = container.readRepository
    val serverToday =
        remember(account.serverTimezone) { ServerDay.today(container.clock.now(), account.serverTimezone) }
    when (destination) {
        Destination.TODAY -> {
            val vm: TodayViewModel = viewModel(key = "today:$scope", factory = container.todayFactory())
            TodayRoute(
                viewModel = vm,
                batch = viewModel(key = "batch:$scope", factory = container.batchActionsFactory()),
                clock = { container.serverClock() },
                onOpenItem = openItem,
                onOpenUpcoming = { onJump(JumpTarget.Screen("/upcoming")) },
                onOpenTasks = { onJump(JumpTarget.Screen("/tasks")) },
                onOpenInsights = { onJump(JumpTarget.Screen("/insights")) }
            )
        }
        Destination.TASKS -> {
            val vm: TasksViewModel = viewModel(key = "tasks:$scope", factory = container.tasksFactory())
            TasksRoute(
                viewModel = vm,
                views = resourceModel("saved-views", scope, container, reads.savedViews()),
                catalog = viewModel(key = "catalog-views:$scope", factory = container.catalogActionsFactory()),
                batch = viewModel(key = "batch:$scope", factory = container.batchActionsFactory()),
                clock = { container.serverClock() },
                onOpenItem = openItem,
                initialFilter = pendingText,
                onFilterApplied = onPendingTextApplied,
                work = container.dispatchers.default
            )
        }
        Destination.SETTINGS -> {
            val vm: SettingsViewModel = viewModel(key = "settings:$scope", factory = container.settingsFactory())
            val local: LocalSettingsViewModel = viewModel(
                key = "local-settings",
                factory = container.localSettingsFactory(LocalContext.current)
            )
            val me by remember(container) { container.people.me() }.observe().collectAsStateWithLifecycle(null)
            val link by container.connectivityMonitor.state.collectAsStateWithLifecycle()
            val online = link == ConnectionState.ONLINE
            val writable = online && account.canWrite
            val save: suspend (String) -> AppResult<Unit> = { name -> container.people.saveMyName(name) }
            SettingsRoute(
                vm,
                local,
                onOpenQueue = { onOpen(DetailRoute.Queue) },
                myName = MyName(
                    me?.value.orEmpty(),
                    save.takeIf { writable },
                    unavailable = when {
                        writable -> null
                        !online -> R.string.error_needs_connection
                        else -> R.string.error_view_only_key
                    }
                )
            )
        }
        Destination.SEARCH -> {
            val vm: SearchViewModel = viewModel(key = "search:$scope", factory = container.searchScreenFactory())
            LaunchedEffect(pendingText) {
                pendingText?.let(vm::onTextChanged)
                onPendingTextApplied()
            }
            SearchRoute(vm, onJump)
        }
        Destination.NOTES -> NotesRoute(
            resourceModel("notes", scope, container, reads.notesWithTotal()),
            serverToday,
            openItem,
            onLoadMore = { reads.loadMoreNotes() }
        )
        Destination.INBOX -> InboxRoute(
            resourceModel("inbox", scope, container, reads.inboxContent(container.todayRepository.asResource())),
            actions = viewModel(key = "inbox-actions:$scope", factory = container.inboxActionsFactory()),
            openItem
        )
        Destination.REVIEW -> InboxRoute(
            resourceModel("inbox", scope, container, reads.inboxContent(container.todayRepository.asResource())),
            actions = viewModel(key = "inbox-actions:$scope", factory = container.inboxActionsFactory()),
            openItem,
            initialTab = InboxTab.CHANGES
        )
        Destination.UPCOMING -> UpcomingRoute(
            resourceModel(
                "upcoming",
                scope,
                container,
                container.taskRepository.asResource().mapValue {
                    UpcomingGroups.group(it, serverToday, ServerDay.zoneOf(account.serverTimezone))
                }
            ),
            openItem
        )
        Destination.PROJECTS -> ProjectsRoute(
            resourceModel("projects-counts", scope, container, reads.projectsWithCounts()),
            catalog = viewModel(key = "catalog:$scope", factory = container.catalogActionsFactory()),
            onOpen = { onOpen(DetailRoute.Project(it)) },
            archived = resourceModel("projects-archived", scope, container, reads.archivedProjects())
        )
        Destination.TREE -> PagedTreeRoute(
            viewModel(key = "tree-paged:$scope", factory = container.treeFactory()),
            resourceModel("tree", scope, container, reads.graph()),
            openItem
        )
        Destination.MAP -> MapRoute(
            resourceModel("map", scope, container, container.maps.overview()),
            openItem,
            onOpenCluster = { onOpen(DetailRoute.MapCluster(it.projectId, it.path)) }
        )
        Destination.INSIGHTS -> InsightsRoute(resourceModel("insights", scope, container, reads.insights()))
        Destination.RECORDS -> RecordsRoute(
            resourceModel("records-overview", scope, container, container.records.overview()),
            onOpenType = { projectId, typeName -> onOpen(DetailRoute.RecordType(projectId, typeName)) }
        )
        Destination.TAGS -> TagsRoute(
            viewModel = resourceModel("tags", scope, container, reads.tags()),
            catalog = viewModel(key = "catalog:$scope", factory = container.catalogActionsFactory()),
            onOpen = { onJump(JumpTarget.Tag(it)) }
        )
        Destination.ACTIVITY -> ActivityRoute(resourceModel("activity", scope, container, reads.activity()), openItem)
        Destination.AGENTS -> AgentsRoute(
            resourceModel("agents", scope, container, reads.agents()),
            catalog = viewModel(key = "catalog-admin:$scope", factory = container.catalogActionsFactory())
        )
        Destination.SOURCES -> SourcesRoute(
            resourceModel("sources", scope, container, reads.sources()),
            catalog = viewModel(key = "catalog-admin:$scope", factory = container.catalogActionsFactory())
        )
        Destination.ARCHIVE -> ArchiveRoute(
            resourceModel("archive", scope, container, reads.archive()),
            catalog = viewModel(key = "catalog-admin:$scope", factory = container.catalogActionsFactory()),
            batch = viewModel(key = "batch:$scope", factory = container.batchActionsFactory()),
            onOpen = openItem
        )
    }
}

@Composable
private fun <D> resourceModel(
    name: String,
    scope: String,
    container: AppContainer,
    resource: Resource<D>
): ResourceViewModel<D> = viewModel(key = "$name:$scope", factory = container.resourceFactory(resource))

/** Now, and the server's zone, for the snooze and due-date choices. */
private fun AppContainer.serverClock() =
    ClockContext(clock.now(), ServerDay.zoneOf(sessionRepository.account.value?.serverTimezone))

/** The screen underneath moves a quarter of its width while the new one slides over it. */
private const val BEHIND_SLIDE_DIVISOR = 4

/** What the animated area shows: the top-level screen (depth 0) or the detail on top of the stack. */
private data class NavState(val depth: Int, val route: DetailRoute?)

/**
 * The top-level screens, one at a time. Each keeps its own saved state (scroll position, filters) while another is
 * shown, and the change between them is a short fade with a slight slide toward the side the new one sits on.
 */
@Composable
internal fun TopLevelHost(
    destination: Destination,
    reduced: Boolean,
    saveable: SaveableStateHolder,
    content: @Composable (Destination) -> Unit
) {
    AnimatedContent(
        targetState = destination,
        transitionSpec = { destinationTransition(initialState, targetState, reduced) },
        label = "destination"
    ) { shown ->
        saveable.SaveableStateProvider("top:${shown.name}") { content(shown) }
    }
}

/** Switching between top-level screens: fade, plus a slide of a fraction of the width along the bar's order. */
private fun destinationTransition(from: Destination, to: Destination, reduced: Boolean): ContentTransform {
    val fade = Motion.feedback<Float>(Motion.FAST)
    val bar = Destination.phoneBar()
    val toward = if (from in bar && to in bar) (bar.indexOf(to) - bar.indexOf(from)).coerceIn(-1, 1) else 0
    if (reduced || toward == 0) return fadeIn(fade) togetherWith fadeOut(fade)
    val move = tween<androidx.compose.ui.unit.IntOffset>(Motion.FAST, easing = Motion.easing)
    return (slideInHorizontally(move) { toward * it / TAB_SLIDE_DIVISOR } + fadeIn(fade)) togetherWith
        (slideOutHorizontally(move) { -toward * it / TAB_SLIDE_DIVISOR } + fadeOut(fade))
}

private const val TAB_SLIDE_DIVISOR = 16
private const val PURGE_STATE_DELAY_MS = 600L

/** Forward slides in from the right, back slides out to it; with reduced motion both only fade. */
private fun screenTransition(from: Int, to: Int, reduced: Boolean): ContentTransform {
    val fade = Motion.feedback<Float>(Motion.BASE)
    if (reduced || navDirection(from, to) == NavDirection.NONE) return fadeIn(fade) togetherWith fadeOut(fade)
    val move = tween<androidx.compose.ui.unit.IntOffset>(Motion.SLOW, easing = Motion.easing)
    return if (navDirection(from, to) == NavDirection.FORWARD) {
        (slideInHorizontally(move) { it } + fadeIn(fade)) togetherWith
            (slideOutHorizontally(move) { -it / BEHIND_SLIDE_DIVISOR } + fadeOut(fade))
    } else {
        (slideInHorizontally(move) { -it / BEHIND_SLIDE_DIVISOR } + fadeIn(fade)) togetherWith
            (slideOutHorizontally(move) { it } + fadeOut(fade))
    }
}
