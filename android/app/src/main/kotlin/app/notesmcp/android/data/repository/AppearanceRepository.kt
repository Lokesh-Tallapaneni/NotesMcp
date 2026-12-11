package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.core.settings.Palette
import app.notesmcp.android.core.settings.PaletteStore
import app.notesmcp.android.data.remote.AppearanceApi
import java.util.concurrent.atomic.AtomicInteger
import kotlinx.coroutines.flow.StateFlow

/** The palette: chosen once for the web and the phone, with a copy on the phone so it opens in it offline. */
class AppearanceRepository(private val api: AppearanceApi, private val store: PaletteStore) {
    val palette: StateFlow<Palette> get() = store.palette

    /** Counts the choices made on this phone, so an answer read before one of them never undoes it. */
    private val choices = AtomicInteger()

    /** Takes the server's choice; when the server cannot be reached the phone keeps its copy. */
    suspend fun refresh(): AppResult<Palette> {
        val asked = choices.get()
        return api.palette().map { Palette.parse(it.palette) }.also { result ->
            if (result is AppResult.Success && choices.get() == asked) store.setPalette(result.value)
        }
    }

    /** Shows [palette] at once and saves it on the server; a refused save puts the previous one back. */
    suspend fun choose(palette: Palette): AppResult<Unit> {
        val before = store.palette.value
        choices.incrementAndGet()
        store.setPalette(palette)
        val saved = api.setPalette(palette.wire).map { }
        if (saved is AppResult.Failure && store.palette.value == palette) store.setPalette(before)
        return saved
    }
}
