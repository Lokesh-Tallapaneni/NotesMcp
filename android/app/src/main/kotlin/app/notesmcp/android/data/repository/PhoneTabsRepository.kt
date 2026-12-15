package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.core.settings.PhoneTabsStore
import app.notesmcp.android.data.remote.AppearanceApi
import java.util.concurrent.atomic.AtomicInteger
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/** The phone bar's tabs: chosen once for the web and the phone, with a copy on the phone so the bar draws offline. */
class PhoneTabsRepository(private val api: AppearanceApi, private val store: PhoneTabsStore) {
    val tabs: StateFlow<List<String>> get() = store.phoneTabs

    /** Counts the choices made on this phone, so an answer read before one of them never undoes it. */
    private val choices = AtomicInteger()

    /** Saves go out one at a time, so the server stores them in the order they were chosen. */
    private val saving = Mutex()

    /** The tabs the server last took; a refused save goes back to these, not to an unsaved choice. */
    @Volatile private var saved: List<String>? = null

    /** Takes the server's choice; when the server cannot be reached the phone keeps its copy. */
    suspend fun refresh(): AppResult<List<String>> {
        val asked = choices.get()
        return api.phoneTabs().map { it.tabs }.also { result ->
            if (result is AppResult.Success && choices.get() == asked) {
                saved = result.value
                store.setPhoneTabs(result.value)
            }
        }
    }

    /**
     * Shows [tabs] at once and saves them on the server, which answers them in the Menu's order. Only the newest
     * choice repaints the bar when its save ends: with the server's order, or with the last saved tabs if refused.
     */
    suspend fun choose(tabs: List<String>): AppResult<Unit> {
        if (saved == null) saved = store.phoneTabs.value
        val mine = choices.incrementAndGet()
        store.setPhoneTabs(tabs)
        return saving.withLock {
            when (val answer = api.setPhoneTabs(tabs)) {
                is AppResult.Success -> {
                    saved = answer.value.tabs
                    if (choices.get() == mine) store.setPhoneTabs(answer.value.tabs)
                    AppResult.Success(Unit)
                }
                is AppResult.Failure -> {
                    if (choices.get() == mine) saved?.let(store::setPhoneTabs)
                    answer
                }
            }
        }
    }
}
