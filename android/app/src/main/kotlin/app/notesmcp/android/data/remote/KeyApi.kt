package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement

/** The key this phone is signed in with, and (for an admin key) every key that can reach the server. */
class KeyApi(private val client: ApiClient) {
    /** Ends this phone's own key on the server, so signing out stops it there too. */
    suspend fun endOwnKey(): AppResult<Unit> =
        client.delete(Endpoints.OWN_KEY, strategy = JsonElement.serializer()).map { }

    /** Tells the server what this phone is called, so the web can list it by name. */
    suspend fun nameOwnKey(deviceName: String): AppResult<Unit> = client.patch(
        Endpoints.OWN_KEY,
        ApiClient.defaultJson.encodeToString(DeviceNameDto.serializer(), DeviceNameDto(deviceName)),
        JsonElement.serializer()
    ).map { }

    /** Every key minted on the server, revoked and expired ones included; an admin key only. */
    suspend fun keys(): AppResult<ApiKeysDto> =
        client.get(Endpoints.API_KEYS, mapOf("limit" to KEY_PAGE.toString()), ApiKeysDto.serializer())

    /** Stops [prefix] working at once; a person's key needs a person's key to revoke it. */
    suspend fun revoke(prefix: String): AppResult<Unit> =
        client.delete(Endpoints.apiKey(prefix), strategy = JsonElement.serializer()).map { }

    /** Signs out every browser signed in to Settings, and every phone that signed in with the password. */
    suspend fun signOutBrowsers(): AppResult<Unit> =
        client.delete(Endpoints.SETTINGS_SESSIONS, strategy = JsonElement.serializer()).map { }

    private companion object {
        const val KEY_PAGE = 200
    }
}

@Serializable
private data class DeviceNameDto(@SerialName("device_name") val deviceName: String)

@Serializable
data class ApiKeysDto(val items: List<ApiKeyDto>)

@Serializable
data class ApiKeyDto(
    val prefix: String,
    val label: String,
    val scope: String,
    val kind: String,
    @SerialName("last_used_at") val lastUsedAt: String?,
    @SerialName("revoked_at") val revokedAt: String?,
    val expired: Boolean
)
