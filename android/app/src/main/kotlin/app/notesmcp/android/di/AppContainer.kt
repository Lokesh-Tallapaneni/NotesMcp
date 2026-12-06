package app.notesmcp.android.di

import android.content.Context
import androidx.glance.appwidget.updateAll
import androidx.room.withTransaction
import app.notesmcp.android.core.connectivity.AndroidNetworkWatcher
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.core.connectivity.ConnectivityMonitor
import app.notesmcp.android.core.connectivity.DefaultConnectivityMonitor
import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.dispatchers.DefaultAppDispatchers
import app.notesmcp.android.core.lock.AppLock
import app.notesmcp.android.core.secure.AndroidSecureStore
import app.notesmcp.android.core.secure.SecureStore
import app.notesmcp.android.core.settings.AppSettings
import app.notesmcp.android.core.settings.SharedPrefsSettings
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.core.time.ServerTimeClock
import app.notesmcp.android.core.time.SystemAppClock
import app.notesmcp.android.core.time.UuidIdGenerator
import app.notesmcp.android.data.local.AppDatabase
import app.notesmcp.android.data.outbox.DefaultOutboxRepository
import app.notesmcp.android.data.outbox.OutboxEnvironment
import app.notesmcp.android.data.outbox.OutboxProcessor
import app.notesmcp.android.data.outbox.OutboxRepository
import app.notesmcp.android.data.outbox.OutboxWindow
import app.notesmcp.android.data.outbox.Transactor
import app.notesmcp.android.data.outbox.WorkManagerOutboxKick
import app.notesmcp.android.data.outbox.kickWhenKeyAccepted
import app.notesmcp.android.data.reminder.ReminderNotifier
import app.notesmcp.android.data.reminder.ReminderScheduler
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.FileApi
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.data.remote.PeopleApi
import app.notesmcp.android.data.remote.ProjectsApi
import app.notesmcp.android.data.remote.RateGate
import app.notesmcp.android.data.remote.TreeApi
import app.notesmcp.android.data.remote.createHttpClient
import app.notesmcp.android.data.repository.AttachmentFiles
import app.notesmcp.android.data.repository.BatchEditor
import app.notesmcp.android.data.repository.CandidateApiFactory
import app.notesmcp.android.data.repository.CatalogEditor
import app.notesmcp.android.data.repository.ChangeReviewer
import app.notesmcp.android.data.repository.CountsRepository
import app.notesmcp.android.data.repository.DefaultBatchEditor
import app.notesmcp.android.data.repository.DefaultCatalogEditor
import app.notesmcp.android.data.repository.DefaultChangeReviewer
import app.notesmcp.android.data.repository.DefaultCountsRepository
import app.notesmcp.android.data.repository.DefaultItemEditor
import app.notesmcp.android.data.repository.DefaultSearchRepository
import app.notesmcp.android.data.repository.DefaultSessionRepository
import app.notesmcp.android.data.repository.DefaultTaskRepository
import app.notesmcp.android.data.repository.DefaultTodayRepository
import app.notesmcp.android.data.repository.ItemEditor
import app.notesmcp.android.data.repository.LocalDataWiper
import app.notesmcp.android.data.repository.MapRepository
import app.notesmcp.android.data.repository.PeopleRepository
import app.notesmcp.android.data.repository.ReadRepository
import app.notesmcp.android.data.repository.RecordsRepository
import app.notesmcp.android.data.repository.SearchRepository
import app.notesmcp.android.data.repository.SessionConnection
import app.notesmcp.android.data.repository.SessionRepository
import app.notesmcp.android.data.repository.SignOut
import app.notesmcp.android.data.repository.TaskRepository
import app.notesmcp.android.data.repository.TodayRepository
import app.notesmcp.android.data.repository.TreeRepository
import app.notesmcp.android.data.sync.SyncEngine
import app.notesmcp.android.data.sync.SyncScheduler
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.edit.touchesComments
import app.notesmcp.android.domain.edit.touchesNotes
import app.notesmcp.android.domain.link.DeepLink
import app.notesmcp.android.widget.TodayWidget
import java.io.File
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * Builds the app's long-lived objects once and hands them out. Wiring only: no logic lives here. Anything that
 * touches disk (the key store, the database) is opened in [warmUp], off the main thread.
 */
class AppContainer(context: Context) {
    private val appContext: Context = context.applicationContext

    /** The app's coroutine dispatchers, injected wherever work must leave the main thread. */
    val dispatchers: AppDispatchers = DefaultAppDispatchers
    val clock: AppClock = SystemAppClock
    private val appScope = CoroutineScope(SupervisorJob() + dispatchers.default)

    val secureStore: SecureStore = AndroidSecureStore(context)
    private val database: AppDatabase by lazy { AppDatabase.open(context) }
    private val http = createHttpClient()

    /** Measures the outbox's resend window on the server's clock, so a phone clock set wrong cannot stretch it. */
    private val serverTime = ServerTimeClock(clock)

    /** One client for JSON and file transfers, so they share the rate gate and the connectivity observer. */
    private val apiClient: ApiClient by lazy {
        ApiClient(
            http,
            SessionConnection(secureStore),
            dispatchers,
            RateGate(clock),
            connectivity,
            serverTime = serverTime
        )
    }

    private val notesApi: NotesApi by lazy { NotesApi(apiClient) }

    private val projectsApi: ProjectsApi by lazy { ProjectsApi(apiClient) }

    private val peopleApi: PeopleApi by lazy { PeopleApi(apiClient) }

    val trees: TreeRepository by lazy { TreeRepository(TreeApi(apiClient)) }

    val maps: MapRepository by lazy {
        MapRepository(notesApi, database.snapshotDao(), ApiClient.defaultJson, clock, dispatchers.default)
    }

    val recordsModule: RecordsModule by lazy {
        RecordsModule(apiClient, database.snapshotDao(), clock, dispatchers.default, sessionRepository, connectivity)
    }
    val records: RecordsRepository get() = recordsModule.repository

    val people: PeopleRepository by lazy {
        PeopleRepository(peopleApi, database.snapshotDao(), ApiClient.defaultJson, clock, dispatchers.default)
    }

    val connectivity: DefaultConnectivityMonitor = DefaultConnectivityMonitor(
        scope = appScope,
        watcher = AndroidNetworkWatcher(context),
        probe = { notesApi.health() }
    )
    val connectivityMonitor: ConnectivityMonitor get() = connectivity

    /** Downloaded attachments, in the cache folder so the system can reclaim them; wiped on sign-out. */
    val attachmentFiles: AttachmentFiles by lazy {
        AttachmentFiles(FileApi(apiClient), connectivity, File(appContext.cacheDir, ATTACHMENT_CACHE))
    }

    private val wiper = LocalDataWiper {
        withContext(dispatchers.io) {
            database.clearAllTables()
            attachmentFiles.clear()
            // What the last person searched for must not greet the next one.
            settings.setRecentSearches(emptyList())
            settings.setRecentProjects(emptyList())
        }
    }

    /** Reads the stored session on creation, so touch it only after [ready]. */
    val sessionRepository: SessionRepository by lazy {
        DefaultSessionRepository(
            store = secureStore,
            candidateApi = CandidateApiFactory { connection ->
                NotesApi(ApiClient(http, connection, dispatchers, RateGate(clock)))
            },
            wiper = wiper,
            unsentActions = { database.outboxDao().observeOpenCount().first() }
        )
    }

    private val syncEngine by lazy {
        SyncEngine(
            notesApi,
            database.itemDao(),
            database.navCountsDao(),
            database.syncStateDao(),
            database.snapshotDao(),
            clock,
            onUnauthorized = { sessionRepository.markKeyRejected() }
        )
    }

    val todayRepository: TodayRepository by lazy {
        DefaultTodayRepository(
            database.itemDao(),
            database.syncStateDao(),
            database.snapshotDao(),
            syncEngine,
            clock,
            serverTimezone = { sessionRepository.account.value?.serverTimezone }
        )
    }
    val taskRepository: TaskRepository by lazy {
        DefaultTaskRepository(database.itemDao(), database.syncStateDao(), database.snapshotDao(), syncEngine, notesApi)
    }
    val countsRepository: CountsRepository by lazy { DefaultCountsRepository(database.navCountsDao(), syncEngine) }

    val syncScheduler: SyncScheduler by lazy {
        SyncScheduler(
            connectivity,
            todayRepository,
            taskRepository,
            countsRepository,
            sessionRepository.keyRejected
        )
    }

    val signOut: SignOut by lazy { SignOut(sessionRepository, wiper) }

    val readRepository: ReadRepository by lazy {
        ReadRepository(
            notesApi,
            database.snapshotDao(),
            database.itemDao(),
            ApiClient.defaultJson,
            clock,
            dispatchers.default,
            projectsApi
        )
    }

    val searchRepository: SearchRepository by lazy {
        DefaultSearchRepository(
            notesApi,
            database.itemDao()::searchTitles,
            readRepository.notes(),
            connectivity,
            records
        )
    }

    private val outboxKick = WorkManagerOutboxKick(context)

    val outboxProcessor: OutboxProcessor by lazy {
        OutboxProcessor(
            api = notesApi,
            outbox = database.outboxDao(),
            items = database.itemDao(),
            clock = serverTime,
            json = ApiClient.defaultJson,
            onUnauthorized = { sessionRepository.markKeyRejected() },
            afterItemSent = { refreshAfterSend() },
            staleAfter = { OutboxWindow.staleAfter(sessionRepository.account.value?.idempotencyDays) }
        )
    }

    val outboxRepository: OutboxRepository by lazy {
        DefaultOutboxRepository(
            outbox = database.outboxDao(),
            items = database.itemDao(),
            transactor = object : Transactor {
                override suspend fun <T> run(block: suspend () -> T): T = database.withTransaction { block() }
            },
            env = OutboxEnvironment(clock, UuidIdGenerator),
            api = notesApi,
            canWrite = { sessionRepository.account.value?.canWrite == true },
            kick = outboxKick,
            afterItemFound = { refreshAfterSend() }
        )
    }

    /** The person's queued changes to existing items, laid over what the item page shows. */
    val queuedChanges: kotlinx.coroutines.flow.Flow<List<app.notesmcp.android.domain.outbox.QueuedChange>> by lazy {
        outboxRepository.actions.map { rows -> rows.mapNotNull { it.change } }
    }

    val itemEditor: ItemEditor by lazy {
        DefaultItemEditor(
            api = notesApi,
            people = peopleApi,
            canWrite = { sessionRepository.account.value?.canWrite == true },
            isOnline = { connectivity.isOnline },
            afterWrite = { id, action -> refreshAfterEdit(id, action) },
            queue = { id, action -> outboxRepository.queueChange(id, action) }
        )
    }

    val changeReviewer: ChangeReviewer by lazy {
        DefaultChangeReviewer(
            api = notesApi,
            canWrite = { sessionRepository.account.value?.canWrite == true },
            isOnline = { connectivity.isOnline },
            afterReview = { reverted ->
                readRepository.inbox().refresh()
                todayRepository.refresh()
                countsRepository.refresh()
                if (reverted) {
                    taskRepository.refresh()
                    readRepository.notes().refresh()
                }
            }
        )
    }

    val catalogEditor: CatalogEditor by lazy {
        DefaultCatalogEditor(
            api = notesApi,
            projects = projectsApi,
            canWrite = { sessionRepository.account.value?.canWrite == true },
            isOnline = { connectivity.isOnline },
            afterWrite = { action ->
                CatalogRefresh(readRepository, taskRepository, todayRepository, countsRepository).after(action)
            },
            canAdmin = { sessionRepository.account.value?.canAdmin == true }
        )
    }

    val settings: AppSettings = SharedPrefsSettings(context.getSharedPreferences("settings", Context.MODE_PRIVATE))

    val appLock: AppLock = AppLock(clock) { settings.lockEnabled.value }

    val reminderNotifier: ReminderNotifier = ReminderNotifier(context)

    val reminderScheduler: ReminderScheduler = ReminderScheduler(context)

    val batchEditor: BatchEditor by lazy {
        DefaultBatchEditor(
            editor = itemEditor,
            bulk = notesApi.bulk,
            canSendNow = { connectivity.isOnline && sessionRepository.account.value?.canWrite == true },
            afterBatch = { refreshAfterBatch() }
        )
    }

    private suspend fun refreshAfterBatch() {
        taskRepository.refresh()
        todayRepository.refresh()
        countsRepository.refresh()
        readRepository.notes().refresh()
    }

    /** After an edit the changed item and every list that shows it are re-read, so nothing shows the old state. */
    private suspend fun refreshAfterEdit(itemId: String, action: ItemAction) {
        readRepository.item(itemId).refresh()
        readRepository.itemHistory(itemId).refresh()
        if (action.touchesComments()) readRepository.itemComments(itemId).refresh()
        if (action is ItemAction.AddAttachment || action is ItemAction.DeleteAttachment) {
            readRepository.itemAttachments(itemId).refresh()
        }
        taskRepository.refresh()
        todayRepository.refresh()
        countsRepository.refresh()
        if (action.touchesNotes()) readRepository.notes().refresh()
    }

    /** After a queued item reaches the server the lists are refreshed so its real row replaces the pending one. */
    private suspend fun refreshAfterSend() {
        taskRepository.refresh()
        readRepository.notes().refresh()
        countsRepository.refresh()
    }

    /** Text shared into the app from another app, waiting for the quick-add sheet to take it. */
    val sharedText = MutableStateFlow<String?>(null)

    /** An item a link or a reminder asked to open; the shell opens it (after unlock) and clears it. */
    val openItem = MutableStateFlow<String?>(null)

    /** A launcher shortcut or the widget asked for this main screen (a key from [DeepLink.SCREENS]). */
    val openScreen = MutableStateFlow<String?>(null)

    /** A `notesmcp://connect` link waiting to fill in the Connect screen. */
    val connectLink = MutableStateFlow<DeepLink.Connect?>(null)

    private val mutableReady = MutableStateFlow(false)

    /** True once the key store and database are open, so the first screen can be chosen without disk reads. */
    val ready: StateFlow<Boolean> = mutableReady

    /** Opens the key store and database in the background; the UI waits for [ready]. */
    fun start() {
        appScope.launch { warmUp() }
    }

    private suspend fun warmUp() {
        withContext(dispatchers.io) {
            secureStore.read()
            database.openHelper.writableDatabase
            database.outboxDao().resetSending()
        }
        mutableReady.value = true
        reminderScheduler.apply(settings.remindersEnabled.value)
        outboxKick.kick()
        appScope.launch {
            // The widget redraws when Today's "act now" list or the lock setting changes.
            val rows = todayRepository.observe().map { today -> today.actNow.map { it.id to it.title } }
            combine(rows, settings.lockEnabled) { list, lock -> list to lock }
                .distinctUntilChanged()
                .collect { TodayWidget().updateAll(appContext) }
        }
        appScope.launch {
            connectivity.state.collect {
                if (it == ConnectionState.ONLINE) {
                    outboxKick.kick()
                    sessionRepository.refreshIdentity()
                }
            }
        }
        appScope.launch { kickWhenKeyAccepted(sessionRepository.keyRejected, outboxKick) }
        appScope.launch { sessionRepository.refreshIdentity() }
    }

    /** For background work that may start before the key store and database are open. */
    suspend fun awaitReady() {
        mutableReady.first { it }
    }
}

/** Folder under the cache directory for downloaded attachments (also named in res/xml/attachment_paths.xml). */
const val ATTACHMENT_CACHE = "attachments"
