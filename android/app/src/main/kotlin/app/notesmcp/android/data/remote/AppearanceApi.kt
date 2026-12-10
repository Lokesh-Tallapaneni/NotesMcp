package app.notesmcp.android.data.remote

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.remote.dto.AppearanceDto

/** The palette chosen in Settings, kept on the server for the web and every phone. */
class AppearanceApi(private val client: ApiClient) {
    suspend fun palette(): AppResult<AppearanceDto> =
        client.get(Endpoints.SETTINGS_APPEARANCE, strategy = AppearanceDto.serializer())

    suspend fun setPalette(wire: String): AppResult<AppearanceDto> = client.put(
        Endpoints.SETTINGS_APPEARANCE,
        ApiClient.defaultJson.encodeToString(AppearanceDto.serializer(), AppearanceDto(wire)),
        strategy = AppearanceDto.serializer()
    )
}
