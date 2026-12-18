package app.notesmcp.android.core.secure

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import app.notesmcp.android.core.logging.AppLog
import java.io.IOException
import java.security.GeneralSecurityException
import java.security.KeyStore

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
private const val NO_DAYS = -1
private const val ANDROID_KEYSTORE = "AndroidKeyStore"

/**
 * [SecureStore] on EncryptedSharedPreferences (AES-256, master key in the Android Keystore).
 *
 * A file this Keystore cannot open (a damaged key, or a file from another phone) is deleted with
 * its key, so the app starts signed out instead of crashing at every launch.
 */
class AndroidSecureStore(private val context: Context) : SecureStore {
    private val prefs: SharedPreferences by lazy {
        try {
            open()
        } catch (e: GeneralSecurityException) {
            startOver(e)
        } catch (e: IOException) {
            startOver(e)
        }
    }

    private fun open(): SharedPreferences {
        val masterKey = MasterKey.Builder(context).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build()
        return EncryptedSharedPreferences.create(
            context,
            FILE_NAME,
            masterKey,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
        )
    }

    private fun startOver(cause: Exception): SharedPreferences {
        AppLog.warn("the saved sign-in could not be opened (${cause.javaClass.simpleName}); signed out")
        context.deleteSharedPreferences(FILE_NAME)
        KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }.deleteEntry(MasterKey.DEFAULT_MASTER_KEY_ALIAS)
        return open()
    }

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
            instanceId = prefs.getString(KEY_INSTANCE, null)
        )
    }
}
