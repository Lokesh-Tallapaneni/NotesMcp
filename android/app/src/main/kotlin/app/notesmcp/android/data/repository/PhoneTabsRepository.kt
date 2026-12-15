package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.core.settings.PhoneTabsStore
import app.notesmcp.android.data.remote.AppearanceApi
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.StateFlow

/** The phone bar's tabs: chosen once for the web and the phone, with a copy on the phone so the bar draws offline. */
class PhoneTabsRepository(private val api: AppearanceApi, private val store: PhoneTabsStore, scope: CoroutineScope) {
    val tabs: StateFlow<List<String>> get() = store.phoneTabs

    private val choice = ServerChoice(scope, { store.phoneTabs.value }, store::setPhoneTabs)

    /** Takes the server's choice; when the server cannot be reached the phone keeps its copy. */
    suspend fun refresh(): AppResult<List<String>> = choice.refresh { api.phoneTabs().map { it.tabs } }

    /** Shows [tabs] at once and saves them on the server, which answers them in the Menu's order. */
    suspend fun choose(tabs: List<String>): AppResult<Unit> =
        choice.choose(tabs) { api.setPhoneTabs(it).map { answer -> answer.tabs } }
}
