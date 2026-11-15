package app.notesmcp.android.data.repository

import app.notesmcp.android.core.secure.SecureStore
import app.notesmcp.android.core.secure.StoredSession
import app.notesmcp.android.data.remote.Connection
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.domain.address.AddressResult
import app.notesmcp.android.domain.address.ServerAddress
import app.notesmcp.android.domain.model.Account
import app.notesmcp.android.domain.model.KeyKind
import app.notesmcp.android.domain.model.KeyScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

sealed interface ConnectOutcome {
    data class Connected(val account: Account) : ConnectOutcome

    data class Failed(val failure: ConnectFailure) : ConnectOutcome
}

interface SessionRepository {
    /** The signed-in account, or null when signed out. */
    val account: StateFlow<Account?>

    /** True after the server refused the stored key (revoked, rotated). Syncing pauses until a new key works. */
    val keyRejected: StateFlow<Boolean>

    fun markKeyRejected()

    suspend fun connect(
        addressInput: String,
        apiKey: String,
        allowInsecure: Boolean,
        progress: ConnectProgress
    ): ConnectOutcome

    /**
     * Asks the server again what the stored key may do (its scope can change after sign-in), and notes a key the
     * server now refuses. An unreachable server changes nothing.
     */
    suspend fun refreshIdentity()

    /** Forgets the key and the address. The caller wipes local data. */
    fun forget()
}

/** The addressed server, read on every request so a new sign-in takes effect at once. */
class SessionConnection(private val store: SecureStore) : Connection {
    override fun baseUrl(): String? = store.read()?.serverUrl

    override fun apiKey(): String? = store.read()?.apiKey
}

/** Makes an API client for a server the user has not signed in to yet (the connection test). */
fun interface CandidateApiFactory {
    fun create(connection: Connection): NotesApi
}

class DefaultSessionRepository(
    private val store: SecureStore,
    private val candidateApi: CandidateApiFactory,
    private val wiper: LocalDataWiper
) : SessionRepository {
    private val mutableAccount = MutableStateFlow(store.read()?.toAccount())
    override val account: StateFlow<Account?> = mutableAccount

    private val mutableKeyRejected = MutableStateFlow(false)
    override val keyRejected: StateFlow<Boolean> = mutableKeyRejected

    override fun markKeyRejected() {
        if (mutableAccount.value != null) mutableKeyRejected.value = true
    }

    override suspend fun connect(
        addressInput: String,
        apiKey: String,
        allowInsecure: Boolean,
        progress: ConnectProgress
    ): ConnectOutcome {
        val address = ServerAddress.parse(addressInput, allowInsecure)
        if (address is AddressResult.Invalid) return ConnectOutcome.Failed(ConnectFailure.BadAddress(address.reason))
        val baseUrl = (address as AddressResult.Valid).baseUrl
        val key = apiKey.trim()
        val api = candidateApi.create(
            object : Connection {
                override fun baseUrl() = baseUrl

                override fun apiKey() = key
            }
        )
        return when (val result = ConnectionTest(api).run(progress)) {
            is ConnectionTestResult.Stopped -> ConnectOutcome.Failed(result.failure)
            is ConnectionTestResult.Passed -> {
                val account = result.identity.toAccount(baseUrl)
                val previous = mutableAccount.value
                if (previous != null && previous.serverUrl != baseUrl) wiper.wipe()
                store.save(account.toStored(key, allowInsecure))
                mutableAccount.value = account
                mutableKeyRejected.value = false
                ConnectOutcome.Connected(account)
            }
        }
    }

    override suspend fun refreshIdentity() {
        val stored = store.read() ?: return
        val api = candidateApi.create(SessionConnection(store))
        when (val result = ConnectionTest(api).run { }) {
            is ConnectionTestResult.Passed -> {
                val account = result.identity.toAccount(stored.serverUrl)
                if (account == mutableAccount.value) return
                store.save(account.toStored(stored.apiKey, stored.allowInsecure))
                mutableAccount.value = account
            }
            is ConnectionTestResult.Stopped ->
                if (result.failure == ConnectFailure.KeyRejected) markKeyRejected()
        }
    }

    override fun forget() {
        store.clear()
        mutableAccount.value = null
        mutableKeyRejected.value = false
    }
}

private fun ConnectedIdentity.toAccount(serverUrl: String) =
    Account(serverUrl, prefix, displayName, scope, kind, serverTimezone, idempotencyDays)

private fun StoredSession.toAccount() = Account(
    serverUrl = serverUrl,
    prefix = prefix,
    displayName = displayName,
    scope = KeyScope.parse(scope),
    kind = KeyKind.parse(kind),
    serverTimezone = serverTimezone,
    idempotencyDays = idempotencyDays
)

private fun Account.toStored(key: String, allowInsecure: Boolean) = StoredSession(
    serverUrl = serverUrl,
    apiKey = key,
    prefix = prefix,
    displayName = displayName,
    scope = scope?.name,
    kind = kind?.name,
    serverTimezone = serverTimezone,
    allowInsecure = allowInsecure,
    idempotencyDays = idempotencyDays
)
