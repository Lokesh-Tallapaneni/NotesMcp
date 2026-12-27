package app.notesmcp.android.ui.navigation

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import app.notesmcp.android.R
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.settings.Palette
import app.notesmcp.android.data.outbox.isLocalRef
import app.notesmcp.android.data.repository.Resource
import app.notesmcp.android.data.repository.asResource
import app.notesmcp.android.data.repository.combineResources
import app.notesmcp.android.data.repository.combineWith
import app.notesmcp.android.data.repository.refreshIfOlderThan
import app.notesmcp.android.data.repository.withQueuedChanges
import app.notesmcp.android.di.AccountContainer
import app.notesmcp.android.di.agentChatFactory
import app.notesmcp.android.di.attachmentFactory
import app.notesmcp.android.di.batchActionsFactory
import app.notesmcp.android.di.catalogActionsFactory
import app.notesmcp.android.di.itemActionsFactory
import app.notesmcp.android.di.localSettingsFactory
import app.notesmcp.android.di.queueFactory
import app.notesmcp.android.di.recordBatchFactory
import app.notesmcp.android.di.recordBoardFactory
import app.notesmcp.android.di.recordCommentsFactory
import app.notesmcp.android.di.recordFormFactory
import app.notesmcp.android.di.resourceFactory
import app.notesmcp.android.di.reviewActionsFactory
import app.notesmcp.android.di.searchFactory
import app.notesmcp.android.di.searchScreenFactory
import app.notesmcp.android.di.serverClock
import app.notesmcp.android.di.settingsFactory
import app.notesmcp.android.di.tasksFactory
import app.notesmcp.android.di.todayFactory
import app.notesmcp.android.di.treeFactory
import app.notesmcp.android.domain.format.Names
import app.notesmcp.android.domain.model.Account
import app.notesmcp.android.domain.model.ItemAttachment
import app.notesmcp.android.domain.model.JumpTarget
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.domain.model.RecordNotice
import app.notesmcp.android.domain.quickadd.AddedItem
import app.notesmcp.android.domain.task.UpcomingGroups
import app.notesmcp.android.domain.time.ServerDay
import app.notesmcp.android.ui.common.ListStepper
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.serverDays
import app.notesmcp.android.ui.feature.attachment.AttachmentRoute
import app.notesmcp.android.ui.feature.inbox.InboxTasksRoute
import app.notesmcp.android.ui.feature.insights.InsightsRoute
import app.notesmcp.android.ui.feature.item.ItemRoute
import app.notesmcp.android.ui.feature.lists.ActivityRoute
import app.notesmcp.android.ui.feature.lists.AgentChatRoute
import app.notesmcp.android.ui.feature.lists.AgentChatsInput
import app.notesmcp.android.ui.feature.lists.AgentConversationsRoute
import app.notesmcp.android.ui.feature.lists.AgentKeysRoute
import app.notesmcp.android.ui.feature.lists.AgentRunRoute
import app.notesmcp.android.ui.feature.lists.AgentsRoute
import app.notesmcp.android.ui.feature.lists.ArchiveRoute
import app.notesmcp.android.ui.feature.lists.AutomationRoute
import app.notesmcp.android.ui.feature.lists.ChatSearchInput
import app.notesmcp.android.ui.feature.lists.ConversationsInput
import app.notesmcp.android.ui.feature.lists.DirectoryInput
import app.notesmcp.android.ui.feature.lists.GroupConversationsRoute
import app.notesmcp.android.ui.feature.lists.NewAgentInput
import app.notesmcp.android.ui.feature.lists.RunLinks
import app.notesmcp.android.ui.feature.lists.RunListActions
import app.notesmcp.android.ui.feature.lists.SourcesRoute
import app.notesmcp.android.ui.feature.lists.TagsRoute
import app.notesmcp.android.ui.feature.map.MapClusterRoute
import app.notesmcp.android.ui.feature.map.MapRoute
import app.notesmcp.android.ui.feature.map.PagedTreeRoute
import app.notesmcp.android.ui.feature.notes.NotesRoute
import app.notesmcp.android.ui.feature.projects.CatalogActionsViewModel
import app.notesmcp.android.ui.feature.projects.ProjectRoute
import app.notesmcp.android.ui.feature.projects.ProjectsRoute
import app.notesmcp.android.ui.feature.queue.PendingItemRoute
import app.notesmcp.android.ui.feature.queue.QueueRoute
import app.notesmcp.android.ui.feature.records.RecordFormRoute
import app.notesmcp.android.ui.feature.records.RecordRoute
import app.notesmcp.android.ui.feature.records.RecordTypeRoute
import app.notesmcp.android.ui.feature.records.RecordsRoute
import app.notesmcp.android.ui.feature.review.AlsoWaiting
import app.notesmcp.android.ui.feature.review.ReviewRoute
import app.notesmcp.android.ui.feature.search.SearchRoute
import app.notesmcp.android.ui.feature.search.SearchViewModel
import app.notesmcp.android.ui.feature.settings.AgentLimitsChoice
import app.notesmcp.android.ui.feature.settings.ConnectedKeysChoice
import app.notesmcp.android.ui.feature.settings.LocalSettingsViewModel
import app.notesmcp.android.ui.feature.settings.MyName
import app.notesmcp.android.ui.feature.settings.PaletteChoice
import app.notesmcp.android.ui.feature.settings.SettingsRoute
import app.notesmcp.android.ui.feature.settings.SettingsViewModel
import app.notesmcp.android.ui.feature.tasks.BatchActionsViewModel
import app.notesmcp.android.ui.feature.tasks.TaskSelecting
import app.notesmcp.android.ui.feature.tasks.TasksRoute
import app.notesmcp.android.ui.feature.tasks.TasksViewModel
import app.notesmcp.android.ui.feature.today.TodayRoute
import app.notesmcp.android.ui.feature.today.TodayViewModel
import app.notesmcp.android.ui.feature.upcoming.UpcomingRoute
import java.time.Duration

@Composable
private fun rememberProjects(container: AccountContainer): List<ProjectSummary> {
    val resource = remember(container) { container.readRepository.projects() }
    val saved by remember(resource) { resource.observe() }.collectAsStateWithLifecycle(initialValue = null)
    // Pickers and breadcrumbs read this list on most screens; a project write refreshes it at once, and otherwise one
    // read every few minutes keeps a project made elsewhere coming in without a request per screen.
    LaunchedEffect(resource) { resource.refreshIfOlderThan(PROJECTS_MAX_AGE, container.clock) }
    return saved?.value.orEmpty()
}

/**
 * One list's batch runner. Each list has its own, so a toast, its Undo and a busy batch stay with the list that
 * started them and never show again, or block swipes, on another list.
 */
@Composable
private fun batchModel(container: AccountContainer, scope: String, list: String): BatchActionsViewModel =
    viewModel(sessionViewModels(), key = "batch:$scope:$list", factory = container.batchActionsFactory())

/** What a read-only task list needs to select rows: the list's batch runner, the server clock, projects for Move. */
@Composable
private fun rememberTaskSelecting(
    container: AccountContainer,
    scope: String,
    list: String,
    projects: List<ProjectSummary> = rememberProjects(container)
): TaskSelecting = TaskSelecting(
    batch = batchModel(container, scope, list),
    clock = { container.serverClock() },
    projects = projects
)

private val PROJECTS_MAX_AGE: Duration = Duration.ofMinutes(5)

@Composable
internal fun DetailScreen(
    container: AccountContainer,
    scope: String,
    route: DetailRoute,
    onBack: () -> Unit,
    onOpen: (DetailRoute) -> Unit,
    onAdded: (AddedItem) -> Unit = {},
    /** The page holds typed values that leaving it would lose, or no longer does. */
    onUnsaved: (Boolean) -> Unit = {},
    /** Leaves the page for another screen, as a tag opening Tasks filtered to it. */
    onJump: (JumpTarget) -> Unit = {}
) {
    val reads = container.readRepository
    when (route) {
        is DetailRoute.AgentChat -> AgentChatRoute(
            viewModel = viewModel(
                key = "agent-chat:$scope:${route.id}",
                factory = container.agentChatFactory(route.id)
            ),
            catalog = catalogModel(container, scope, CatalogScreens.AGENTS),
            onBack = onBack,
            onAdded = onAdded,
            links = runLinks(container, onOpen, onJump),
            focusPost = route.postId,
            exportChat = container::exportChat
        )
        is DetailRoute.AgentRun -> AgentRunRoute(
            viewModel = resourceModel("agent-run:${route.id}", scope, container, container.agentRuns.run(route.id)),
            catalog = catalogModel(container, scope, CatalogScreens.AGENTS),
            changes = container.live.chatChanges(),
            links = runLinks(container, onOpen, onJump),
            onOpenChat = { onOpen(DetailRoute.AgentChat(it)) },
            onBack = onBack
        )
        is DetailRoute.Automation -> AutomationRoute(
            viewModel = resourceModel(
                "automation:${route.id}",
                scope,
                container,
                container.agentRuns.overview(route.id)
            ),
            changes = container.live.chatChanges(),
            runs = runActions(container, onOpen),
            links = runLinks(container, onOpen, onJump),
            onBack = onBack
        )
        is DetailRoute.Conversations -> {
            val input = ConversationsInput(
                changes = container.live.chatChanges(),
                usage = container.live.usage(),
                onOpen = { onOpen(DetailRoute.AgentChat(it)) },
                onBack = onBack,
                search = ChatSearchInput(container.agentSessions::searchChats) { chat, post ->
                    onOpen(DetailRoute.AgentChat(chat, post))
                }
            )
            val catalog = catalogModel(container, scope, CatalogScreens.AGENTS)
            val agents = container.agentSessions
            if (route.group) {
                GroupConversationsRoute(
                    resourceModel("group-page:${route.id}", scope, container, agents.groupPage(route.id)),
                    catalog,
                    input
                ) { title, start -> agents.startGroupConversation(route.id, title, start) }
            } else {
                AgentConversationsRoute(
                    resourceModel("agent-page:${route.id}", scope, container, agents.agentPage(route.id)),
                    catalog,
                    input
                ) { title, start -> agents.startAgentConversation(route.id, title, start) }
            }
        }
        DetailRoute.AgentAdmin -> AgentKeysRoute(
            resourceModel("agents", scope, container, reads.agents(), AGENTS_INTERVAL_MS),
            catalog = catalogModel(container, scope, CatalogScreens.AGENTS),
            onBack = onBack
        )
        DetailRoute.Queue -> QueueRoute(
            viewModel = viewModel(sessionViewModels(), key = "queue:$scope", factory = container.queueFactory()),
            onBack = onBack
        )
        is DetailRoute.Item -> if (isLocalRef(route.id)) {
            PendingItemRoute(
                viewModel = viewModel(sessionViewModels(), key = "queue:$scope", factory = container.queueFactory()),
                localRef = route.id,
                onBack = onBack
            )
        } else {
            ItemRoute(
                viewModel = resourceModel(
                    "item:${route.id}",
                    scope,
                    container,
                    reads.item(route.id).withQueuedChanges(container.outbox.queuedChanges),
                    OPEN_ITEM_INTERVAL_MS
                ),
                actions = viewModel(
                    key = "item-actions:$scope:${route.id}",
                    factory = container.itemActionsFactory(route.id)
                ),
                history = resourceModel(
                    "history:${route.id}",
                    scope,
                    container,
                    reads.itemHistory(route.id),
                    OPEN_ITEM_INTERVAL_MS
                ),
                projects = resourceModel("projects", scope, container, reads.projects()),
                comments = resourceModel("comments:${route.id}", scope, container, reads.itemComments(route.id)),
                attachments = resourceModel(
                    "attachments:${route.id}",
                    scope,
                    container,
                    reads.itemAttachments(route.id),
                    OPEN_ITEM_INTERVAL_MS
                ),
                search = viewModel(key = "picker:$scope:${route.id}", factory = container.searchFactory()),
                clock = { container.serverClock() },
                onBack = onBack,
                onOpenItem = { onOpen(DetailRoute.Item(it)) },
                onOpenProject = { onOpen(DetailRoute.Project(it)) },
                onOpenAttachment = { onOpen(DetailRoute.Attachment(it.id, it.name, it.mimeType, it.sizeBytes)) },
                onOpenTag = { onJump(JumpTarget.Tag(it)) },
                headerEnd = { ListStepper(route.id) }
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
            definition = resourceModel(
                "record-type:${route.projectId}:${route.typeName}",
                scope,
                container,
                container.records.definition(route.projectId, route.typeName)
            ),
            views = resourceModel(
                "record-views:${route.projectId}:${route.typeName}",
                scope,
                container,
                container.records.views(route.projectId, route.typeName),
                followsItems = false
            ),
            rows = { query ->
                resourceModel(
                    "records:${route.projectId}:${route.typeName}:${query.encode()}",
                    scope,
                    container,
                    container.records.rows(route.projectId, route.typeName, query)
                )
            },
            onLoadMore = { query -> container.records.loadMoreRows(route.projectId, route.typeName, query) },
            title = Names.human(route.typeName),
            onBack = onBack,
            onOpenRecord = { onOpen(DetailRoute.Record(it)) },
            batch = viewModel(
                key = "record-batch:$scope:${route.projectId}:${route.typeName}",
                factory = container.recordBatchFactory(route.projectId, route.typeName)
            ),
            board = viewModel(
                key = "record-board:$scope:${route.projectId}:${route.typeName}",
                factory = container.recordBoardFactory(route.projectId)
            )
        )
        is DetailRoute.Record -> RecordRoute(
            resourceModel("record:${route.id}", scope, container, container.records.record(route.id)),
            comments = viewModel(
                key = "record-comments:$scope:${route.id}",
                factory = container.recordCommentsFactory(route.id)
            ),
            onBack = onBack,
            onOpenRecord = { onOpen(DetailRoute.Record(it)) },
            onOpenItem = { onOpen(DetailRoute.Item(it)) },
            onEdit = { onOpen(DetailRoute.RecordForm(it.projectId, it.typeName, it.id)) },
            headerEnd = { ListStepper(route.id) }
        )
        is DetailRoute.RecordForm -> RecordFormRoute(
            viewModel = viewModel(
                key = "record-form:$scope:${route.projectId}:${route.typeName}:${route.recordId}",
                factory = container.recordFormFactory(route.projectId, route.typeName, route.recordId)
            ),
            typeName = route.typeName,
            onBack = onBack,
            onUnsaved = onUnsaved,
            onSaved = { saved, edited ->
                container.recordsModule.notice.value =
                    RecordNotice(route.typeName, saved.title, edited, saved.id, saved.breaks)
                onBack()
            }
        )
        is DetailRoute.Project -> {
            val projects = rememberProjects(container)
            ProjectRoute(
                catalog = catalogModel(container, scope, CatalogScreens.PROJECTS),
                projects = projects,
                viewModel = resourceModel("project:${route.id}", scope, container, reads.project(route.id)),
                onBack = onBack,
                onOpenItem = { onOpen(DetailRoute.Item(it)) },
                selecting = rememberTaskSelecting(container, scope, "project:${route.id}", projects)
            )
        }
    }
}

@Composable
internal fun TopLevelScreen(
    container: AccountContainer,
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
    val days = remember(account.serverTimezone) { serverDays(container.clock, account.serverTimezone) }
    val serverToday by days.collectAsStateWithLifecycle(
        remember(account.serverTimezone) { ServerDay.today(container.clock.now(), account.serverTimezone) }
    )
    when (destination) {
        Destination.TODAY -> {
            val vm: TodayViewModel = viewModel(key = "today:$scope", factory = container.todayFactory())
            TodayRoute(
                viewModel = vm,
                batch = batchModel(container, scope, "today"),
                clock = { container.serverClock() },
                onOpenItem = openItem,
                onOpenUpcoming = { onJump(JumpTarget.Screen("/upcoming")) },
                onOpenTasks = { onJump(JumpTarget.Screen("/tasks")) },
                onOpenInsights = { onJump(JumpTarget.Screen("/insights")) },
                projects = rememberProjects(container),
                onOpenProject = { onOpen(DetailRoute.Project(it)) }
            )
        }
        Destination.TASKS -> {
            val vm: TasksViewModel = viewModel(key = "tasks:$scope", factory = container.tasksFactory())
            TasksRoute(
                viewModel = vm,
                views = resourceModel("saved-views", scope, container, reads.savedViews(), followsItems = false),
                catalog = catalogModel(container, scope, CatalogScreens.VIEWS),
                batch = batchModel(container, scope, "tasks"),
                clock = { container.serverClock() },
                onOpenItem = openItem,
                initialFilter = pendingText,
                onFilterApplied = onPendingTextApplied,
                work = container.dispatchers.default,
                projects = rememberProjects(container)
            )
        }
        Destination.SETTINGS -> {
            val vm: SettingsViewModel = viewModel(key = "settings:$scope", factory = container.settingsFactory())
            val local: LocalSettingsViewModel = viewModel(
                key = "local-settings",
                factory = container.localSettingsFactory(LocalContext.current)
            )
            val me by remember(container) { container.people.me().observe() }.collectAsStateWithLifecycle(null)
            val link by container.connectivityMonitor.state.collectAsStateWithLifecycle()
            val online = link == ConnectionState.ONLINE
            val writable = online && account.canWrite
            val save: suspend (String) -> AppResult<Unit> = { name -> container.people.saveMyName(name) }
            val choose: suspend (Palette) -> AppResult<Unit> = { picked -> container.appearance.choose(picked) }
            val palette by container.appearance.palette.collectAsStateWithLifecycle()
            val chooseTabs: suspend (List<String>) -> AppResult<Unit> = { tabs -> container.phoneTabs.choose(tabs) }
            val unavailable = when {
                writable -> null
                !online -> R.string.error_needs_connection
                else -> R.string.error_view_only_key
            }
            SettingsRoute(
                vm,
                local,
                onOpenQueue = { onOpen(DetailRoute.Queue) },
                myName = MyName(me?.value.orEmpty(), save.takeIf { writable }, unavailable),
                palette = PaletteChoice(palette, choose.takeIf { writable }, unavailable),
                tabs = tabsChoice(
                    container.phoneTabs.tabs.collectAsStateWithLifecycle().value,
                    account.canAdmin,
                    chooseTabs.takeIf { writable },
                    unavailable
                ),
                agentLimits = AgentLimitsChoice(
                    container.agentSessions::limits,
                    container.agentSessions::setLimits,
                    R.string.error_needs_connection.takeUnless { online }
                ).takeIf { account.canAdmin },
                connectedKeys = ConnectedKeysChoice(
                    container.connectedKeys::list,
                    container.connectedKeys::revoke,
                    ownPrefix = account.prefix,
                    now = { container.clock.now() },
                    unavailable = R.string.error_needs_connection.takeUnless { online },
                    signOutBrowsers = container.connectedKeys::signOutBrowsers,
                    signOutHere = { container.signOut() }
                ).takeIf { account.canAdmin },
                thisAccount = thisAccount(container.phone)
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
        Destination.INBOX -> InboxTasksRoute(
            resourceModel("inbox-tasks", scope, container, reads.inboxTasks()),
            openItem,
            onLoadMore = { reads.loadMoreInbox() },
            selecting = rememberTaskSelecting(container, scope, "inbox")
        )
        Destination.REVIEW -> {
            val counts by remember(container) { container.sync.counts.observe() }.collectAsStateWithLifecycle(null)
            ReviewRoute(
                resourceModel("review", scope, container, reads.reviewContent()),
                actions = viewModel(key = "inbox-actions:$scope", factory = container.reviewActionsFactory()),
                openItem,
                elsewhere = AlsoWaiting(agents = counts?.agents ?: 0, sources = counts?.sourcesAttention ?: 0),
                onJump = { place -> onJump(JumpTarget.Screen("/" + place.name.lowercase())) }
            )
        }
        Destination.UPCOMING -> UpcomingRoute(
            resourceModel(
                "upcoming",
                scope,
                container,
                combineResources(reads.datedTasks(), container.sync.tasks.asResource()) { dated, saved ->
                    dated to saved
                }
                    .combineWith(days) { (dated, saved), today ->
                        UpcomingGroups.group(
                            UpcomingGroups.withLocal(dated.tasks, saved),
                            today,
                            ServerDay.zoneOf(account.serverTimezone),
                            dated.overdueMore
                        )
                    }
            ),
            openItem,
            selecting = rememberTaskSelecting(container, scope, "upcoming")
        )
        Destination.PROJECTS -> ProjectsRoute(
            resourceModel("projects-counts", scope, container, reads.projectsWithCounts()),
            catalog = catalogModel(container, scope, CatalogScreens.PROJECTS),
            onOpen = { onOpen(DetailRoute.Project(it)) },
            archived = resourceModel("projects-archived", scope, container, reads.archivedProjects()),
            starred = starredProjects(container)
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
        Destination.INSIGHTS -> InsightsRoute(
            resourceModel("insights", scope, container, reads.insights()),
            onOpenProject = { onOpen(DetailRoute.Project(it)) }
        )
        Destination.RECORDS -> RecordsRoute(
            resourceModel("records-overview", scope, container, container.records.overview()),
            onOpenType = { projectId, typeName -> onOpen(DetailRoute.RecordType(projectId, typeName)) }
        )
        Destination.TAGS -> TagsRoute(
            viewModel = resourceModel("tags", scope, container, reads.tags()),
            catalog = catalogModel(container, scope, CatalogScreens.TAGS),
            onOpen = { onJump(JumpTarget.Tag(it)) }
        )
        Destination.ACTIVITY -> ActivityRoute(resourceModel("activity", scope, container, reads.activity()), openItem)
        Destination.AGENTS -> AgentsRoute(
            resourceModel("agents", scope, container, reads.agents(), AGENTS_INTERVAL_MS),
            catalog = catalogModel(container, scope, CatalogScreens.AGENTS),
            chats = AgentChatsInput(
                chats = resourceModel("agent-chats", scope, container, container.agentSessions.chatList()),
                changes = container.live.chatChanges(),
                createGroup = container.agentSessions::createGroup,
                onOpen = { onOpen(DetailRoute.AgentChat(it)) },
                directory = DirectoryInput(
                    agents = resourceModel("agents-view", scope, container, container.agentSessions.agentsView()),
                    groups = resourceModel("groups-view", scope, container, container.agentSessions.groupsView()),
                    usage = container.live.usage(),
                    onOpenAgent = { onOpen(DetailRoute.Conversations(it, group = false)) },
                    onOpenGroup = { onOpen(DetailRoute.Conversations(it, group = true)) },
                    runs = resourceModel("agent-runs", scope, container, container.agentRuns.runs()),
                    runActions = runActions(container, onOpen)
                ),
                search = ChatSearchInput(container.agentSessions::searchChats) { chat, post ->
                    onOpen(DetailRoute.AgentChat(chat, post))
                },
                newAgent = NewAgentInput(container.agentSessions::newAgentForm, container.agentSessions::createAgent)
            ),
            onOpenKeys = { onOpen(DetailRoute.AgentAdmin) }
        )
        Destination.SOURCES -> SourcesRoute(
            resourceModel("sources", scope, container, reads.sources()),
            catalog = catalogModel(container, scope, CatalogScreens.SOURCES)
        )
        Destination.ARCHIVE -> ArchiveRoute(
            resourceModel("archive", scope, container, reads.archive()),
            catalog = catalogModel(container, scope, CatalogScreens.ARCHIVE),
            batch = batchModel(container, scope, "archive"),
            onOpen = openItem,
            onLoadMore = { reads.loadMoreArchive() },
            countEmptied = { reads.archivedLocalCount() }
        )
    }
}

/** Where a run and its conversation lead. */
private fun runLinks(
    container: AccountContainer,
    onOpen: (DetailRoute) -> Unit,
    onJump: (JumpTarget) -> Unit
) = RunLinks(
    onItem = { onOpen(DetailRoute.Item(it)) },
    onAutomation = { onOpen(DetailRoute.Automation(it)) },
    onReview = { onJump(JumpTarget.Screen("/review")) },
    onRun = { run -> onOpen(run.chatId?.let { DetailRoute.AgentChat(it) } ?: DetailRoute.AgentRun(run.id)) },
    runAgain = container.agentRuns::runAgain
)

private fun runActions(container: AccountContainer, onOpen: (DetailRoute) -> Unit) = RunListActions(
    onOpenChat = { onOpen(DetailRoute.AgentChat(it)) },
    onOpenRun = { onOpen(DetailRoute.AgentRun(it)) },
    onOpenAutomation = { onOpen(DetailRoute.Automation(it)) },
    onEarlier = container.agentRuns::showEarlier
)

@Composable
private fun <D> resourceModel(
    name: String,
    scope: String,
    container: AccountContainer,
    resource: Resource<D>,
    intervalMs: Long? = null,
    followsItems: Boolean = true
): ResourceViewModel<D> = viewModel(
    key = "$name:$scope",
    factory = intervalMs?.let { container.resourceFactory(resource, it, followsItems) }
        ?: container.resourceFactory(resource, followsItems = followsItems)
)

/** Keys and rules change rarely; the chats above them follow the live stream. */
private const val AGENTS_INTERVAL_MS = 60_000L

/** An open item is read again every minute, like Today, so a change made elsewhere shows while it is open. */
private const val OPEN_ITEM_INTERVAL_MS = 60_000L

/**
 * Which screens share one catalog-actions model. Each kind has its own, so a running "Sync all sources" or "Empty the
 * archive" neither dims nor drops a tap on Agents, and one screen's toast never shows on another. A page shares its
 * list's on purpose: a project archived on its page, or a chat on its own, closes it and the list shows the Undo.
 */
private enum class CatalogScreens { PROJECTS, TAGS, VIEWS, AGENTS, SOURCES, ARCHIVE }

/** The catalog actions (projects, tags, views, admin) behind [screens]. */
@Composable
private fun catalogModel(container: AccountContainer, scope: String, screens: CatalogScreens): CatalogActionsViewModel =
    viewModel(
        sessionViewModels(),
        key = "catalog-${screens.name.lowercase()}:$scope",
        factory = container.catalogActionsFactory()
    )

/** The starred projects' ids, from the sidebar list the counts carry (kept offline with them). */
@Composable
private fun starredProjects(container: AccountContainer): Set<String> {
    val counts by remember(container) {
        container.sync.counts.observe()
    }.collectAsStateWithLifecycle(initialValue = null)
    return counts?.projects.orEmpty().filter { it.starred }.mapTo(mutableSetOf()) { it.id }
}
