package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.core.settings.PhoneTabsStore
import app.notesmcp.android.data.remote.AppearanceApi
import java.util.concurrent.atomic.AtomicInteger
import kotlinx.coroutines.flow.StateFlow

/** The phone bar's tabs: chosen once for the web and the phone, with a copy on the phone so the bar draws offline. */
class PhoneTabsRepository(private val api: AppearanceApi, private val store: PhoneTabsStore) {
    val tabs: StateFlow<List<String>> get() = store.phoneTabs

    /** Counts the choices made on this phone, so an answer read before one of them never undoes it. */
    private val choices = AtomicInteger()

    /** Takes the server's choice; when the server cannot be reached the phone keeps its copy. */
    suspend fun refresh(): AppResult<List<String>> {
        val asked = choices.get()
        return api.phoneTabs().map { it.tabs }.also { result ->
            if (result is AppResult.Success && choices.get() == asked) store.setPhoneTabs(result.value)
        }
    }

    /** Shows [tabs] at once and saves them on the server, which answers them in the Menu's order. */
    suspend fun choose(tabs: List<String>): AppResult<Unit> {
        val before = store.phoneTabs.value
        choices.incrementAndGet()
        store.setPhoneTabs(tabs)
        return when (val saved = api.setPhoneTabs(tabs)) {
            is AppResult.Success -> {
                if (store.phoneTabs.value == tabs) store.setPhoneTabs(saved.value.tabs)
                AppResult.Success(Unit)
            }
            is AppResult.Failure -> {
                if (store.phoneTabs.value == tabs) store.setPhoneTabs(before)
                saved
            }
        }
    }
}
