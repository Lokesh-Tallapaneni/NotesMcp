package app.notesmcp.android.di

import android.content.Context
import androidx.glance.appwidget.updateAll
import app.notesmcp.android.core.connectivity.AndroidNetworkWatcher
import app.notesmcp.android.core.connectivity.ApiRevisionWatch
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.core.connectivity.ConnectivityMonitor
import app.notesmcp.android.core.connectivity.DefaultConnectivityMonitor
import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.dispatchers.DefaultAppDispatchers
import app.notesmcp.android.core.lock.AppLock
import app.notesmcp.android.core.lock.AppPin
import app.notesmcp.android.core.lock.EncryptedPinStore
import app.notesmcp.android.core.lock.followLockRequirement
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.secure.AndroidSecureStore
import app.notesmcp.android.core.secure.SecureStore
import app.notesmcp.android.core.settings.AppSettings
import app.notesmcp.android.core.settings.SharedPrefsSettings
import app.notesmcp.android.core.settings.appLocked
import app.notesmcp.android.core.settings.isAppLocked
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.core.time.ServerTimeClock
import app.notesmcp.android.core.time.SystemAppClock
import app.notesmcp.android.data.local.AppDatabase
import app.notesmcp.android.data.outbox.DiscardHold
import app.notesmcp.android.data.outbox.kickWhenKeyAccepted
import app.notesmcp.android.data.reminder.AgentChatNotifier
import app.notesmcp.android.data.reminder.AgentChatScheduler
import app.notesmcp.android.data.reminder.ReminderNotifier
import app.notesmcp.android.data.reminder.ReminderScheduler
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.AppearanceApi
import app.notesmcp.android.data.remote.FileApi
import app.notesmcp.android.data.remote.KeyApi
import app.notesmcp.android.data.remote.LiveEvents
import app.notesmcp.android.data.remote.MapApi
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.data.remote.PeopleApi
import app.notesmcp.android.data.remote.ProjectsApi
import app.notesmcp.android.data.remote.RateGate
import app.notesmcp.android.data.remote.TreeApi
import app.notesmcp.android.data.remote.createHttpClient
import app.notesmcp.android.data.repository.AgentSessionsRepository
import app.notesmcp.android.data.repository.AppearanceRepository
import app.notesmcp.android.data.repository.AttachmentFiles
import app.notesmcp.android.data.repository.CandidateApiFactory
import app.notesmcp.android.data.repository.ConnectedKeysRepository
import app.notesmcp.android.data.repository.DefaultSearchRepository
import app.notesmcp.android.data.repository.DefaultSessionRepository
import app.notesmcp.android.data.repository.DeviceDataWiper
import app.notesmcp.android.data.repository.MapRepository
import app.notesmcp.android.data.repository.PeopleRepository
import app.notesmcp.android.data.repository.PhoneTabsRepository
import app.notesmcp.android.data.repository.ReadRepository
import app.notesmcp.android.data.repository.RecordsRepository
import app.notesmcp.android.data.repository.SearchRepository
import app.notesmcp.android.data.repository.SessionConnection
import app.notesmcp.android.data.repository.SessionRepository
import app.notesmcp.android.data.repository.SignOut
import app.notesmcp.android.data.repository.TreeRepository
import app.notesmcp.android.data.sync.LiveConnection
import app.notesmcp.android.domain.link.DeepLink
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.domain.time.ServerDay
import app.notesmcp.android.ui.designsystem.components.ToastTiming
import app.notesmcp.android.ui.feature.item.ClockContext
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
import kotlinx.coroutines.sync.Mutex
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

    /** Whether the app and the server speak the same API revision, from the header of every answer. */
    val apiRevision = ApiRevisionWatch()

    /** One client for JSON and file transfers, so they share the rate gate and the connectivity observer. */
    private val apiClient: ApiClient by lazy {
        ApiClient(
            http,
            SessionConnection(secureStore),
            dispatchers,
            RateGate(clock),
            connectivity,
            serverTime = serverTime,
            apiRevision = apiRevision
        )
    }

    private val notesApi: NotesApi by lazy { NotesApi(apiClient) }

    private val projectsApi: ProjectsApi by lazy { ProjectsApi(apiClient) }

    private val peopleApi: PeopleApi by lazy { PeopleApi(apiClient) }

    val trees: TreeRepository by lazy { TreeRepository(TreeApi(apiClient)) }

    val maps: MapRepository by lazy {
        MapRepository(MapApi(apiClient), database.snapshotDao(), ApiClient.defaultJson, clock, dispatchers.default)
    }

    val recordsModule: RecordsModule by lazy {
        RecordsModule(apiClient, database.snapshotDao(), clock, dispatchers.default, sessionRepository, connectivity)
    }
    val records: RecordsRepository get() = recordsModule.repository

    val appearance: AppearanceRepository by lazy { AppearanceRepository(AppearanceApi(apiClient), settings, appScope) }
    val connectedKeys: ConnectedKeysRepository by lazy { ConnectedKeysRepository(KeyApi(apiClient)) }

    val phoneTabs: PhoneTabsRepository by lazy { PhoneTabsRepository(AppearanceApi(apiClient), settings, appScope) }

    val agentSessions: AgentSessionsRepository by lazy {
        AgentSessionsRepository(
            notesApi.agents,
            outbox.agentPosts,
            database.snapshotDao(),
            ApiClient.defaultJson,
            clock,
            dispatchers.default
        )
    }

    /** The chat as a Markdown file in this app's cache, ready to share. */
    suspend fun exportChat(chat: Chat): AppResult<File> =
        agentSessions.exportChat(chat, File(appContext.cacheDir, EXPORT_CACHE))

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

    /** Work on the signed-in account's data; sign-out holds it, so no check straddles the wipe. */
    val accountWork = Mutex()

    private val wiper = DeviceDataWiper(
        clearDatabase = { withContext(dispatchers.io) { database.clearAllTables() } },
        clearAttachments = { withContext(dispatchers.io) { attachmentFiles.clear() } },
        clearExports = { withContext(dispatchers.io) { File(appContext.cacheDir, EXPORT_CACHE).deleteRecursively() } },
        clearRecents = {
            settings.setRecentSearches(emptyList())
            settings.setRecentProjects(emptyList())
        },
        clearReminders = {
            reminderNotifier.clearAll()
            settings.forgetNotified()
        }
    )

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

    val sync: SyncModule by lazy {
        SyncModule(notesApi, database, clock, connectivity, sessionRepository, live.itemChanges(), live.connected)
    }

    val signOut: SignOut by lazy {
        SignOut(sessionRepository, accountWork, endKey = { KeyApi(apiClient).endOwnKey() }, wiper = wiper)
    }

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

    /** The server's live events while the app is in the foreground (MainActivity starts and stops it). */
    val live: LiveConnection by lazy {
        LiveConnection(LiveEvents(http, SessionConnection(secureStore), dispatchers.io), appScope)
    }

    val outbox: OutboxModule by lazy {
        OutboxModule(appContext, notesApi, database, clock, serverTime, sessionRepository) {
            editing.refresh.afterWrite()
        }
    }

    /** Discards wait out the toast's Undo (the same 8 s) on the app's scope, so leaving the page keeps them. */
    val discards: DiscardHold by lazy { DiscardHold(outbox.repository, appScope, ToastTiming.ACTION_MS) }

    val editing: EditingModule by lazy {
        EditingModule(
            apiClient,
            notesApi,
            sessionRepository,
            connectivity,
            readRepository,
            sync
        ) { outbox.repository }
    }

    val settings: AppSettings = SharedPrefsSettings(context.getSharedPreferences("settings", Context.MODE_PRIVATE))

    /** The app's own PIN, for a phone with no screen lock. */
    val appPin: AppPin = AppPin(
        EncryptedPinStore(context),
        clock
    )

    val appLock: AppLock = AppLock(clock) { settings.isAppLocked }

    val reminderNotifier: ReminderNotifier = ReminderNotifier(context)

    val reminderScheduler: ReminderScheduler = ReminderScheduler(context)

    /** Text shared into the app from another app, waiting for the quick-add sheet to take it. */
    val sharedText = MutableStateFlow<String?>(null)

    /** An item a link or a reminder asked to open; the shell opens it (after unlock) and clears it. */
    val openItem = MutableStateFlow<String?>(null)

    /** A chat with agents its notification asked to open; the shell opens it (after unlock) and clears it. */
    val openChat = MutableStateFlow<String?>(null)

    val agentChatNotifier: AgentChatNotifier = AgentChatNotifier(context)
    val agentChatScheduler: AgentChatScheduler = AgentChatScheduler(context)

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
        outbox.kick.kick()
        appScope.launch {
            // The widget redraws when Today's "act now" list changes or the app locks or unlocks.
            val rows = sync.today.observe().map { today -> today.actNow.map { it.id to it.title } }
            combine(rows, settings.appLocked()) { list, lock -> list to lock }
                .distinctUntilChanged()
                .collect { TodayWidget().updateAll(appContext) }
        }
        appScope.launch {
            connectivity.state.collect {
                if (it == ConnectionState.ONLINE) {
                    outbox.kick.kick()
                    sessionRepository.refreshIdentity()
                }
            }
        }
        appScope.launch { kickWhenKeyAccepted(sessionRepository.keyRejected, outbox.kick) }
        // A stream the server turned away opens again once the key is accepted.
        appScope.launch { kickWhenKeyAccepted(sessionRepository.keyRejected) { live.resume() } }
        appScope.launch { sessionRepository.refreshIdentity() }
        appScope.launch {
            // Only a key that sees agent chats checks them; signing out or a narrower key stops the check.
            sessionRepository.account
                .map { it?.canAdmin == true }
                .distinctUntilChanged()
                .collect(agentChatScheduler::apply)
        }
        appScope.launch {
            // A key that runs agents always locks the app; a narrower key or signing out leaves the choice to you.
            val runsAgents = sessionRepository.account.map { it?.canAdmin == true }
            followLockRequirement(runsAgents, settings::setLockRequired, appLock)
        }
    }

    /** For background work that may start before the key store and database are open. */
    suspend fun awaitReady() {
        mutableReady.first { it }
    }
}

/** Folder under the cache directory for downloaded attachments (also named in res/xml/attachment_paths.xml). */
const val ATTACHMENT_CACHE = "attachments"

/** Shared chat exports; matches the "exports" cache-path in attachment_paths.xml. */
const val EXPORT_CACHE = "exports"

/** Now, and the server's zone, for the snooze and due-date choices and the quick-add line. */
fun AppContainer.serverClock() =
    ClockContext(clock.now(), ServerDay.zoneOf(sessionRepository.account.value?.serverTimezone))
