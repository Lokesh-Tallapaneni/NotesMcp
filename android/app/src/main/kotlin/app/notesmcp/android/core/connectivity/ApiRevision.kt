package app.notesmcp.android.core.connectivity

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/** The server's API revision this build was made for; the server raises it on any breaking change. */
const val BUILT_FOR_API_REVISION = 1

/** The header every server answer carries its API revision in. */
const val API_REVISION_HEADER = "X-NotesMCP-API-Revision"

/** Which side is behind when the app and the server speak different API revisions. */
enum class ApiMismatch { APP_IS_OLDER, SERVER_IS_OLDER }

/**
 * Compares the API revision of each answer with [builtFor], so an out-of-step app or server is named once instead of
 * failing screen by screen. An answer without the header says nothing, since it may not come from the server.
 */
class ApiRevisionWatch(private val builtFor: Int = BUILT_FOR_API_REVISION) {
    private val state = MutableStateFlow<ApiMismatch?>(null)

    val mismatch: StateFlow<ApiMismatch?> = state.asStateFlow()

    fun heard(header: String?) {
        val revision = header?.trim()?.toIntOrNull() ?: return
        state.value = when {
            revision > builtFor -> ApiMismatch.APP_IS_OLDER
            revision < builtFor -> ApiMismatch.SERVER_IS_OLDER
            else -> null
        }
    }
}
