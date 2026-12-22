package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.map
import app.notesmcp.android.data.remote.ApiKeysDto
import app.notesmcp.android.data.remote.KeyApi
import app.notesmcp.android.domain.model.ConnectedKey
import app.notesmcp.android.domain.model.KeyKind
import app.notesmcp.android.domain.model.KeyScope

/** The keys that can still reach the server, for Settings on an admin phone, and revoking one of them. */
class ConnectedKeysRepository(private val api: KeyApi) {
    suspend fun list(): AppResult<List<ConnectedKey>> = api.keys().map(::connectedKeys)

    suspend fun revoke(prefix: String): AppResult<Unit> = api.revoke(prefix)

    suspend fun signOutBrowsers(): AppResult<Unit> = api.signOutBrowsers()
}

/** Only keys that still work, the most recently used first and never-used ones last. */
internal fun connectedKeys(answer: ApiKeysDto): List<ConnectedKey> = answer.items
    .filter { it.revokedAt == null && !it.expired }
    .sortedByDescending { it.lastUsedAt.orEmpty() }
    .map { ConnectedKey(it.prefix, it.label, KeyKind.parse(it.kind), KeyScope.parse(it.scope), it.lastUsedAt) }
