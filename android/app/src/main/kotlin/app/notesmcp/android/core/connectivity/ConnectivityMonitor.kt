package app.notesmcp.android.core.connectivity

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.launchIn
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.launch

/** What the app knows about reaching the server (spec 6). A 429 is not offline: the server answered. */
enum class ConnectionState { ONLINE, OFFLINE, SERVER_ERROR }

/** The single source of truth for connectivity; nothing else talks to ConnectivityManager. */
interface ConnectivityMonitor {
    val state: StateFlow<ConnectionState>

    val isOnline: Boolean get() = state.value == ConnectionState.ONLINE
}

/** Whether the device has a validated network at all. Wrapped so the monitor can be tested without Android. */
interface NetworkWatcher {
    val hasNetwork: Flow<Boolean>
}

private const val SERVER_ERRORS_BEFORE_BANNER = 2
private val DEFAULT_BACKOFF_SECONDS = listOf(5L, 15L, 60L, 300L)

/**
 * Offline when requests cannot reach the server or the radio is gone; back online as soon as any request is
 * answered. While not online it asks [probe] (a request to /health) after 5 s, 15 s, 60 s and then every 5 min;
 * the probe's own answer flips the state through [onAnswered].
 */
class DefaultConnectivityMonitor(
    private val scope: CoroutineScope,
    watcher: NetworkWatcher,
    private val probe: suspend () -> Unit,
    private val backoffSeconds: List<Long> = DEFAULT_BACKOFF_SECONDS
) : ConnectivityMonitor,
    RequestObserver {
    private val mutableState = MutableStateFlow(ConnectionState.ONLINE)
    override val state: StateFlow<ConnectionState> = mutableState

    private val lock = Any()
    private var probeJob: Job? = null
    private var consecutiveServerErrors = 0

    /** What the device last reported; null until it does. */
    @Volatile private var deviceHasNetwork: Boolean? = null

    init {
        watcher.hasNetwork
            .onEach { available ->
                deviceHasNetwork = available
                if (available) networkRegained() else markOffline()
            }
            .launchIn(scope)
    }

    override fun onAnswered() {
        synchronized(lock) {
            consecutiveServerErrors = 0
            mutableState.value = ConnectionState.ONLINE
            probeJob?.cancel()
            probeJob = null
        }
    }

    /**
     * The phone has a network but the server refused or could not be reached: the server is down, so the
     * banner says so instead of "You're offline" (E-B3). Without a known network it is offline.
     */
    override fun onUnreachable() {
        if (deviceHasNetwork != true) return markOffline()
        synchronized(lock) { mutableState.value = ConnectionState.SERVER_ERROR }
        startProbing()
    }

    /** One timeout is enough for the banner: the person already waited the whole timeout. Offline stays offline. */
    override fun onNoAnswer() {
        synchronized(lock) {
            if (mutableState.value != ConnectionState.OFFLINE) mutableState.value = ConnectionState.SERVER_ERROR
        }
        startProbing()
    }

    override fun onServerTrouble() {
        synchronized(lock) {
            consecutiveServerErrors++
            if (consecutiveServerErrors >= SERVER_ERRORS_BEFORE_BANNER) {
                mutableState.value = ConnectionState.SERVER_ERROR
            }
        }
        startProbing()
    }

    private fun networkRegained() {
        if (mutableState.value != ConnectionState.ONLINE) scope.launch { probe() }
        startProbing()
    }

    private fun markOffline() {
        mutableState.value = ConnectionState.OFFLINE
        startProbing()
    }

    private fun startProbing() {
        synchronized(lock) {
            if (mutableState.value == ConnectionState.ONLINE || probeJob?.isActive == true) return
            probeJob = scope.launch {
                var attempt = 0
                while (mutableState.value != ConnectionState.ONLINE) {
                    delay(backoffSeconds[minOf(attempt, backoffSeconds.lastIndex)] * MILLIS)
                    probe()
                    attempt++
                }
            }
        }
    }

    private companion object {
        const val MILLIS = 1000L
    }
}
