package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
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

    /**
     * The new address may be another server and [unsent] queued actions would be wiped with the old data. Nothing
     * was saved; connect again with `discardUnsent` once the user agrees.
     */
    data class ConfirmDiscard(val unsent: Int) : ConnectOutcome
}

/** A password sign-in: the key the server made for this phone, or why it did not make one. */
sealed interface SignInOutcome {
    data class Key(val key: String) : SignInOutcome

    data class Failed(val failure: ConnectFailure) : SignInOutcome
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
        discardUnsent: Boolean = false,
        progress: ConnectProgress
    ): ConnectOutcome

    /**
     * Trades the sign-in password and a code from the authenticator app for a key at [addressInput]. Nothing is
     * stored: the caller connects with the key, which runs the usual test. [admin] asks for a key that also runs
     * this server's agents.
     */
    suspend fun signIn(
        addressInput: String,
        password: String,
        code: String,
        admin: Boolean,
        allowInsecure: Boolean
    ): SignInOutcome

    /**
     * Asks the server again what the stored key may do (its scope can change after sign-in), and notes a key the
     * server now refuses. An unreachable server changes nothing.
     */
    suspend fun refreshIdentity()

    /** Signs in with [session], a key for the server this one is on already: its saved copies and queue stay. */
    fun replaceKey(session: StoredSession)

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
    private val wiper: LocalDataWiper,
    private val unsentActions: suspend () -> Int,
    /** True when another account on this phone is on that server already. */
    private val takenByAnother: (Account) -> Boolean = { false },
    /** Tells that server what this phone is called. */
    private val namePhone: suspend (Connection) -> AppResult<Unit> = { AppResult.Success(Unit) }
) : SessionRepository {
    private val mutableAccount = MutableStateFlow(store.read()?.toAccount())
    override val account: StateFlow<Account?> = mutableAccount

    private val mutableKeyRejected = MutableStateFlow(false)
    override val keyRejected: StateFlow<Boolean> = mutableKeyRejected

    /** The key the server knows this phone's name for. */
    private var namedKey: String? = null

    /** Best effort: the name only labels the phone on the web, so a failure waits for the next refresh. */
    private suspend fun tellName() {
        val key = store.read()?.apiKey ?: return
        if (key == namedKey) return
        if (namePhone(SessionConnection(store)) is AppResult.Success) namedKey = key
    }

    override fun markKeyRejected() {
        if (mutableAccount.value != null) mutableKeyRejected.value = true
    }

    override suspend fun signIn(
        addressInput: String,
        password: String,
        code: String,
        admin: Boolean,
        allowInsecure: Boolean
    ): SignInOutcome {
        val address = ServerAddress.parse(addressInput, allowInsecure)
        if (address is AddressResult.Invalid) return SignInOutcome.Failed(ConnectFailure.BadAddress(address.reason))
        val baseUrl = (address as AddressResult.Valid).baseUrl
        val api = candidateApi.create(
            object : Connection {
                override fun baseUrl() = baseUrl

                override fun apiKey(): String? = null
            }
        )
        return when (val result = api.phoneSignIn(password, code.trim(), admin)) {
            is AppResult.Success -> SignInOutcome.Key(result.value.key)
            is AppResult.Failure -> SignInOutcome.Failed(result.error.toSignInFailure())
        }
    }

    override suspend fun connect(
        addressInput: String,
        apiKey: String,
        allowInsecure: Boolean,
        discardUnsent: Boolean,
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
            is ConnectionTestResult.Passed ->
                adopt(result.identity.toAccount(baseUrl), key, allowInsecure, discardUnsent)
        }
    }

    /**
     * Another address for the same server (same instance id) keeps the saved copies and the queue. A different or
     * unknown server wipes them, but asks first when that would lose unsent actions; so does the same address now
     * answered by a different server (reinstalled, with a new instance id), whose ids the old copies would not find.
     * With no session to compare (the phone lost its key store), copies still here count as another server's.
     */
    private suspend fun adopt(
        account: Account,
        key: String,
        allowInsecure: Boolean,
        discardUnsent: Boolean
    ): ConnectOutcome {
        val previous = mutableAccount.value
        val stays = previous != null && !previous.isOtherServerThan(account)
        if (!stays && takenByAnother(account)) return ConnectOutcome.Failed(ConnectFailure.AlreadyHere)
        if (!stays) {
            val unsent = unsentActions()
            if (unsent > 0 && !discardUnsent) return ConnectOutcome.ConfirmDiscard(unsent)
            wiper.wipe()
        }
        store.save(account.toStored(key, allowInsecure))
        mutableAccount.value = account
        mutableKeyRejected.value = false
        tellName()
        return ConnectOutcome.Connected(account)
    }

    override suspend fun refreshIdentity() {
        val stored = store.read() ?: return
        val api = candidateApi.create(SessionConnection(store))
        when (val result = ConnectionTest(api).run { }) {
            is ConnectionTestResult.Passed -> {
                // Signed out, or given another key, while the server was answering: that answer is no longer ours.
                if (store.read()?.apiKey != stored.apiKey) return
                val account = result.identity.toAccount(stored.serverUrl)
                if (account != mutableAccount.value) {
                    store.save(account.toStored(stored.apiKey, stored.allowInsecure))
                    mutableAccount.value = account
                }
                tellName()
            }
            is ConnectionTestResult.Stopped ->
                if (result.failure == ConnectFailure.KeyRejected) markKeyRejected()
        }
    }

    override fun replaceKey(session: StoredSession) {
        store.save(session)
        mutableAccount.value = session.toAccount()
        mutableKeyRejected.value = false
    }

    override fun forget() {
        store.clear()
        mutableAccount.value = null
        mutableKeyRejected.value = false
    }
}

private fun ConnectedIdentity.toAccount(serverUrl: String) =
    Account(serverUrl, prefix, displayName, scope, kind, serverTimezone, idempotencyDays, instanceId, timezoneSource)

private fun StoredSession.toAccount() = Account(
    serverUrl = serverUrl,
    prefix = prefix,
    displayName = displayName,
    scope = KeyScope.parse(scope),
    kind = KeyKind.parse(kind),
    serverTimezone = serverTimezone,
    idempotencyDays = idempotencyDays,
    instanceId = instanceId,
    timezoneSource = timezoneSource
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
    idempotencyDays = idempotencyDays,
    instanceId = instanceId,
    timezoneSource = timezoneSource
)
