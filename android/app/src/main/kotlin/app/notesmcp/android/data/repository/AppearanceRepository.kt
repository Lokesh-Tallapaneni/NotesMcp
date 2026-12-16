package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.core.settings.Palette
import app.notesmcp.android.core.settings.PaletteStore
import app.notesmcp.android.data.remote.AppearanceApi
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.StateFlow

/** The palette: chosen once for the web and the phone, with a copy on the phone so it opens in it offline. */
class AppearanceRepository(private val api: AppearanceApi, private val store: PaletteStore, scope: CoroutineScope) {
    val palette: StateFlow<Palette> get() = store.palette

    private val choice = ServerChoice(scope, { store.palette.value }, store::setPalette)

    /** Takes the server's choice; when the server cannot be reached the phone keeps its copy. */
    suspend fun refresh(): AppResult<Palette> = choice.refresh { api.palette().map { Palette.parse(it.palette) } }

    /** Shows [palette] at once and saves it on the server; a refused save puts the last saved one back. */
    suspend fun choose(
        palette: Palette
    ): AppResult<Unit> = choice.choose(palette) { api.setPalette(it.wire).map { _ -> it } }
}
