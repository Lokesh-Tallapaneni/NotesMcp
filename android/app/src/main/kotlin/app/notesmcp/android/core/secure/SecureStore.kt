package app.notesmcp.android.core.secure

/** Everything remembered about the signed-in server. Only [apiKey] is secret; all of it is stored encrypted. */
data class StoredSession(
    val serverUrl: String,
    val apiKey: String,
    val prefix: String,
    val displayName: String?,
    val scope: String?,
    val kind: String?,
    val serverTimezone: String?,
    val allowInsecure: Boolean,
    val idempotencyDays: Int? = null,
    val instanceId: String? = null,
    val timezoneSource: String? = null
) {
    /** Never prints the key, so a log line or crash report cannot leak it. */
    override fun toString(): String = "StoredSession(serverUrl=$serverUrl, prefix=$prefix, scope=$scope, kind=$kind)"
}

/** Keystore-backed storage for the session. The one place the API key is persisted. */
interface SecureStore {
    fun read(): StoredSession?

    fun save(session: StoredSession)

    fun clear()
}
