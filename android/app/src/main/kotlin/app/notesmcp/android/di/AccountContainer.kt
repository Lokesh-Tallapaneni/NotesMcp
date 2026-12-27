package app.notesmcp.android.di

import android.content.Context
import app.notesmcp.android.core.connectivity.AndroidNetworkWatcher
import app.notesmcp.android.core.connectivity.ApiRevisionWatch
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.core.connectivity.ConnectivityMonitor
import app.notesmcp.android.core.connectivity.DefaultConnectivityMonitor
import app.notesmcp.android.core.device.deviceName
import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.secure.AndroidSecureStore
import app.notesmcp.android.core.secure.SecureStore
import app.notesmcp.android.core.settings.AccountSettings
import app.notesmcp.android.core.settings.AppSettings
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.core.time.ServerTimeClock
import app.notesmcp.android.data.local.AppDatabase
import app.notesmcp.android.data.outbox.DiscardHold
import app.notesmcp.android.data.outbox.WorkManagerOutboxKick
import app.notesmcp.android.data.outbox.kickWhenKeyAccepted
import app.notesmcp.android.data.reminder.clearNotices
import app.notesmcp.android.data.reminder.tellRunsWaiting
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
import app.notesmcp.android.data.repository.AgentRunsRepository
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
import app.notesmcp.android.domain.model.Chat
import app.notesmcp.android.ui.designsystem.components.ToastTiming
import java.io.File
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

/**
 * Everything that belongs to one signed-in account: its key, database, server clients, sync, outbox and caches. Two
 * accounts share nothing but what [phone] owns, so one's data cannot reach the other. Wiring only: no logic lives
 * here. Anything that touches disk is opened in [warmUp], off the main thread.
 */
class AccountContainer(val phone: AppContainer, val id: String, private val files: AccountFiles) {
    private val appContext: Context = phone.appContext
    val dispatchers: AppDispatchers = phone.dispatchers
    val clock: AppClock = phone.clock

    /** Ends with the account, so a signed-out one leaves nothing running. */
    private val scope = CoroutineScope(SupervisorJob() + dispatchers.default)

    val secureStore: SecureStore = AndroidSecureStore(appContext, files.session)
    private val database: AppDatabase by lazy { AppDatabase.open(appContext, files.database) }
    private val http = phone.http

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

    val appearance: AppearanceRepository by lazy { AppearanceRepository(AppearanceApi(apiClient), settings, scope) }
    val connectedKeys: ConnectedKeysRepository by lazy { ConnectedKeysRepository(KeyApi(apiClient)) }

    val phoneTabs: PhoneTabsRepository by lazy { PhoneTabsRepository(AppearanceApi(apiClient), settings, scope) }

    private val agentsModule: AgentsModule by lazy {
        AgentsModule(notesApi, outbox.agentPosts, database.snapshotDao(), clock, dispatchers.default)
    }
    val agentSessions: AgentSessionsRepository get() = agentsModule.sessions
    val agentRuns: AgentRunsRepository get() = agentsModule.runs

    /** The chat as a Markdown file in this app's cache, ready to share. */
    suspend fun exportChat(chat: Chat): AppResult<File> =
        agentSessions.exportChat(chat, files.exports)

    val people: PeopleRepository by lazy {
        PeopleRepository(peopleApi, database.snapshotDao(), ApiClient.defaultJson, clock, dispatchers.default)
    }

    val connectivity: DefaultConnectivityMonitor = DefaultConnectivityMonitor(
        scope = scope,
        watcher = AndroidNetworkWatcher(appContext),
        probe = { notesApi.health() }
    )
    val connectivityMonitor: ConnectivityMonitor get() = connectivity

    /** Downloaded attachments, in the cache folder so the system can reclaim them; wiped on sign-out. */
    val attachmentFiles: AttachmentFiles by lazy {
        AttachmentFiles(FileApi(apiClient), connectivity, files.attachments)
    }

    /** Work on the signed-in account's data; sign-out holds it, so no check straddles the wipe. */
    val accountWork = Mutex()

    private val wiper = DeviceDataWiper(
        clearDatabase = { withContext(dispatchers.io) { database.wipe() } },
        clearAttachments = { withContext(dispatchers.io) { attachmentFiles.clear() } },
        clearExports = { withContext(dispatchers.io) { files.exports.deleteRecursively() } },
        clearRecents = {
            settings.setRecentSearches(emptyList())
            settings.setRecentProjects(emptyList())
        },
        clearReminders = {
            clearNotices(appContext, id)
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
            unsentActions = { database.outboxDao().observeOpenCount().first() },
            takenByAnother = { phone.accounts.anotherIsOn(it, id) },
            namePhone = { KeyApi(ApiClient(http, it, dispatchers, RateGate(clock))).nameOwnKey(deviceName(appContext)) }
        )
    }

    val sync: SyncModule by lazy {
        SyncModule(notesApi, database, clock, connectivity, sessionRepository, live.itemChanges(), live.connected)
    }

    val signOut: SignOut by lazy {
        SignOut(
            sessionRepository,
            accountWork,
            endKey = { KeyApi(apiClient).endOwnKey() },
            wiper = wiper,
            signedOut = { was, keyLeftWorking -> phone.leave(this, was, keyLeftWorking) }
        )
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
        LiveConnection(LiveEvents(http, SessionConnection(secureStore), dispatchers.io), scope)
    }

    val outbox: OutboxModule by lazy {
        val kick = WorkManagerOutboxKick(appContext, id)
        OutboxModule(kick, notesApi, database, clock, serverTime, sessionRepository) {
            editing.refresh.afterWrite()
        }
    }

    /** Discards wait out the toast's Undo (the same 8 s) on the app's scope, so leaving the page keeps them. */
    val discards: DiscardHold by lazy { DiscardHold(outbox.repository, scope, ToastTiming.ACTION_MS) }

    val editing: EditingModule by lazy {
        EditingModule(
            apiClient,
            notesApi,
            sessionRepository,
            connectivity,
            readRepository,
            sync,
            EditingCalls({ scope.launch { accountWork.withLock { tellRunsWaiting(announceNew = false) } } }) {
                outbox.repository
            }
        )
    }

    /** The phone's settings, with this account's own tabs, recents and shown notifications. */
    val settings: AppSettings = files.settings?.let { AccountSettings(phone.settings, it) } ?: phone.settings

    private val mutableReady = MutableStateFlow(false)

    /** True once the key store and database are open, so the first screen can be chosen without disk reads. */
    val ready: StateFlow<Boolean> = mutableReady

    /** Opens the key store and database in the background; the UI waits for [ready]. */
    fun start() {
        scope.launch { warmUp() }
    }

    private suspend fun warmUp() {
        withContext(dispatchers.io) {
            secureStore.read()
            database.openHelper.writableDatabase
            database.outboxDao().resetSending()
        }
        mutableReady.value = true
        outbox.kick.kick()
        scope.launch {
            connectivity.state.collect {
                if (it == ConnectionState.ONLINE) {
                    outbox.kick.kick()
                    sessionRepository.refreshIdentity()
                }
            }
        }
        scope.launch { kickWhenKeyAccepted(sessionRepository.keyRejected, outbox.kick) }
        // A stream the server turned away opens again once the key is accepted.
        scope.launch { kickWhenKeyAccepted(sessionRepository.keyRejected) { live.resume() } }
        scope.launch { sessionRepository.refreshIdentity() }
    }

    /**
     * Ends everything that runs for this account and forgets its key; the container is done after it. The files go
     * at the next start ([AccountFiles.deleteLeftOver]): a screen still closing may be reading the database.
     */
    fun end() {
        live.stop()
        outbox.kick.cancel()
        sessionRepository.forget()
        scope.cancel()
    }

    /** For background work that may start before the key store and database are open. */
    suspend fun awaitReady() {
        mutableReady.first { it }
    }
}
