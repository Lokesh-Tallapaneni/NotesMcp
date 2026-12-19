package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import kotlinx.serialization.json.JsonElement

/** The key this phone is signed in with. */
class KeyApi(private val client: ApiClient) {
    /** Ends this phone's own key on the server, so signing out stops it there too. */
    suspend fun endOwnKey(): AppResult<Unit> =
        client.delete(Endpoints.SETTINGS_OWN_KEY, strategy = JsonElement.serializer()).map { }
}
