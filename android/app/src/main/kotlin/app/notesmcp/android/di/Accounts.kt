package app.notesmcp.android.di

import android.content.SharedPreferences
import app.notesmcp.android.core.accounts.AccountList
import app.notesmcp.android.core.accounts.SavedAccount
import app.notesmcp.android.core.time.UuidIdGenerator
import app.notesmcp.android.domain.format.AccountNames
import app.notesmcp.android.domain.model.Account
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.flatMapLatest
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

private const val KEY_LIST = "list"

/** The open account, or over it the account being added, whose Connect screen shows. */
data class OnScreen(val open: AccountContainer, val adding: AccountContainer?)

/** Every account on this phone, each with a container of its own, and which one is open. */
@OptIn(ExperimentalCoroutinesApi::class)
class Accounts(
    private val phone: AppContainer,
    private val prefs: SharedPreferences,
    private val scope: CoroutineScope
) {
    private val changes = Mutex()

    /** Waits for the account being added to connect. */
    private var joining: Job? = null
    private val containers = mutableMapOf<String, AccountContainer>()
    private val mutableList = MutableStateFlow(AccountList.decode(prefs.getString(KEY_LIST, null), AccountFiles.FIRST))
    val list: StateFlow<AccountList> = mutableList

    val open: StateFlow<AccountContainer> =
        list.map { of(it.openId) }.stateIn(scope, SharingStarted.Eagerly, of(list.value.openId))

    /** What the app shows, as one value so that no frame shows the old account between adding and opening. */
    val onScreen: StateFlow<OnScreen> =
        list.map(::onScreen).stateIn(scope, SharingStarted.Eagerly, onScreen(list.value))

    /** True while any account's key runs agents: the app then always locks. */
    val anyRunsAgents: Flow<Boolean> = list.map { saved -> saved.accounts.map { of(it.id) } }
        .distinctUntilChanged()
        .flatMapLatest { all ->
            combine(all.map { it.sessionRepository.account }) { found -> found.any { it?.canAdmin == true } }
        }
        .distinctUntilChanged()

    fun all(): List<AccountContainer> = list.value.accounts.map { of(it.id) }

    /** The account [id] names, or null when it was signed out: background work for it then ends. */
    fun find(
        id: String
    ): AccountContainer? = id.takeIf { list.value.accounts.any { saved -> saved.id == it } }?.let(::of)

    /** What to call an account where only several need telling apart; null when the phone has one. */
    fun nameWhenSeveral(id: String): String? {
        val saved = saved(id)?.takeIf { list.value.accounts.size > 1 } ?: return null
        return AccountNames.of(saved.name, of(id).sessionRepository.account.value)
    }

    /** True when an account other than [id] is on [account]'s server; one still being added joins it instead. */
    fun anotherIsOn(account: Account, id: String): Boolean = saved(id) != null &&
        all().any { it.id != id && it.sessionRepository.account.value?.isOtherServerThan(account) == false }

    fun saved(id: String): SavedAccount? = list.value.accounts.firstOrNull { it.id == id }

    /** Opens the stores of every account, and ends an add the last run of the app left open. */
    suspend fun start() {
        val saved = list.value
        val known = saved.accounts.map { it.id } + listOfNotNull(saved.adding)
        withContext(phone.dispatchers.io) { AccountFiles.deleteLeftOver(phone.appContext, known.toSet()) }
        all().forEach { it.start() }
        saved.adding?.let { id ->
            val left = of(id)
            left.start()
            left.awaitReady()
            // Killed between connecting and joining the others: the sign-in was made, so it is kept.
            if (left.sessionRepository.account.value != null) join() else cancelAdding()
        }
    }

    fun switchTo(id: String) = update { it.opening(id) }

    fun rename(id: String, name: String) =
        update { it.changing(id) { a -> a.copy(name = name.trim().ifEmpty { null }) } }

    fun setMuted(id: String, muted: Boolean) = update { it.changing(id) { a -> a.copy(muted = muted) } }

    /** Opens Connect for another account; those already here stay signed in. */
    fun startAdding() {
        if (list.value.adding != null || !list.value.canAdd) return
        val id = UuidIdGenerator.newId()
        val new = of(id)
        new.start()
        update { it.startAdding(id) }
        joining = scope.launch {
            new.awaitReady()
            new.sessionRepository.account.first { it != null }
            join()
        }
    }

    fun stopAdding() {
        scope.launch { cancelAdding() }
    }

    /** Back out of adding: nothing of it stays. */
    private suspend fun cancelAdding() = changes.withLock {
        val id = list.value.adding ?: return@withLock
        joining?.cancel()
        update { it.stopAdding() }
        discard(id)
    }

    /**
     * The account being added has connected. A server already here takes the new key instead, so its saved copies and
     * unsent changes stay and nothing is listed twice.
     */
    private suspend fun join() = changes.withLock {
        val id = list.value.adding ?: return@withLock
        val new = of(id)
        val account = new.sessionRepository.account.value ?: return@withLock
        val twin = all().firstOrNull { it.sessionRepository.account.value?.isOtherServerThan(account) == false }
        if (twin == null) {
            update { it.added() }
        } else {
            new.secureStore.read()?.let(twin.sessionRepository::replaceKey)
            update { it.stopAdding().opening(twin.id) }
            discard(id)
            // The key is new to the server: its access is read again and it gets this phone's name.
            scope.launch { twin.sessionRepository.refreshIdentity() }
        }
    }

    /** After a sign-out: the account leaves the phone, unless it is the only one, which then shows Connect. */
    suspend fun remove(id: String) = changes.withLock {
        update { it.without(id) }
        if (saved(id) == null) discard(id)
    }

    private fun discard(id: String) {
        synchronized(containers) { containers.remove(id) }?.end()
    }

    private fun onScreen(list: AccountList) = OnScreen(of(list.openId), list.adding?.let(::of))

    private fun of(id: String): AccountContainer = synchronized(containers) {
        containers.getOrPut(id) { AccountContainer(phone, id, AccountFiles.of(phone.appContext, id)) }
    }

    @Synchronized
    private fun update(change: (AccountList) -> AccountList) {
        val next = change(mutableList.value)
        if (next == mutableList.value) return
        prefs.edit().putString(KEY_LIST, next.encode()).apply()
        mutableList.value = next
    }
}
