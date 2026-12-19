package app.notesmcp.android.core.secure

import android.content.Context
import android.content.SharedPreferences

private const val FILE_NAME = "notesmcp_session"
private const val KEY_URL = "server_url"
private const val KEY_API = "api_key"
private const val KEY_PREFIX = "prefix"
private const val KEY_NAME = "display_name"
private const val KEY_SCOPE = "scope"
private const val KEY_KIND = "kind"
private const val KEY_ZONE = "server_timezone"
private const val KEY_INSECURE = "allow_insecure"
private const val KEY_IDEMPOTENCY = "idempotency_days"
private const val KEY_INSTANCE = "instance_id"
private const val KEY_ZONE_SOURCE = "server_timezone_source"
private const val NO_DAYS = -1

/**
 * [SecureStore] on [EncryptedPrefs]. A saved sign-in this phone cannot open is dropped, so the app starts signed
 * out instead of crashing at every launch.
 */
class AndroidSecureStore(private val context: Context) : SecureStore {
    private val prefs: SharedPreferences by lazy { EncryptedPrefs.open(context, FILE_NAME) }

    @Volatile
    private var cached: StoredSession? = null

    @Volatile
    private var loaded = false

    override fun read(): StoredSession? {
        if (!loaded) {
            cached = load()
            loaded = true
        }
        return cached
    }

    override fun save(session: StoredSession) {
        prefs.edit()
            .putString(KEY_URL, session.serverUrl)
            .putString(KEY_API, session.apiKey)
            .putString(KEY_PREFIX, session.prefix)
            .putString(KEY_NAME, session.displayName)
            .putString(KEY_SCOPE, session.scope)
            .putString(KEY_KIND, session.kind)
            .putString(KEY_ZONE, session.serverTimezone)
            .putBoolean(KEY_INSECURE, session.allowInsecure)
            .putInt(KEY_IDEMPOTENCY, session.idempotencyDays ?: NO_DAYS)
            .putString(KEY_INSTANCE, session.instanceId)
            .putString(KEY_ZONE_SOURCE, session.timezoneSource)
            .apply()
        cached = session
        loaded = true
    }

    override fun clear() {
        prefs.edit().clear().apply()
        cached = null
        loaded = true
    }

    private fun load(): StoredSession? {
        val url = prefs.getString(KEY_URL, null) ?: return null
        val key = prefs.getString(KEY_API, null) ?: return null
        return StoredSession(
            serverUrl = url,
            apiKey = key,
            prefix = prefs.getString(KEY_PREFIX, "").orEmpty(),
            displayName = prefs.getString(KEY_NAME, null),
            scope = prefs.getString(KEY_SCOPE, null),
            kind = prefs.getString(KEY_KIND, null),
            serverTimezone = prefs.getString(KEY_ZONE, null),
            allowInsecure = prefs.getBoolean(KEY_INSECURE, false),
            idempotencyDays = prefs.getInt(KEY_IDEMPOTENCY, NO_DAYS).takeIf { it != NO_DAYS },
            instanceId = prefs.getString(KEY_INSTANCE, null),
            timezoneSource = prefs.getString(KEY_ZONE_SOURCE, null)
        )
    }
}
