package app.notesmcp.android.core.secure

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import app.notesmcp.android.core.logging.AppLog
import java.io.IOException
import java.security.GeneralSecurityException
import java.security.KeyStore

private const val ANDROID_KEYSTORE = "AndroidKeyStore"

/**
 * Preferences encrypted with a key in the Android Keystore (AES-256), the one way the app keeps a secret.
 *
 * A file this phone cannot open (copied from another phone, or its key damaged) is deleted and started empty,
 * so the app does not crash at every launch; only when that fails too is the Keystore key replaced.
 */
object EncryptedPrefs {
    fun open(context: Context, fileName: String): SharedPreferences =
        attempt(context, fileName) ?: run {
            context.deleteSharedPreferences(fileName)
            attempt(context, fileName)
        } ?: run {
            KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }.deleteEntry(MasterKey.DEFAULT_MASTER_KEY_ALIAS)
            context.deleteSharedPreferences(fileName)
            create(context, fileName)
        }

    private fun attempt(context: Context, fileName: String): SharedPreferences? =
        try {
            create(context, fileName)
        } catch (e: GeneralSecurityException) {
            AppLog.warn("$fileName could not be opened (${e.javaClass.simpleName}); starting it empty")
            null
        } catch (e: IOException) {
            AppLog.warn("$fileName could not be opened (${e.javaClass.simpleName}); starting it empty")
            null
        }

    private fun create(context: Context, fileName: String): SharedPreferences {
        val masterKey = MasterKey.Builder(context).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build()
        return EncryptedSharedPreferences.create(
            context,
            fileName,
            masterKey,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
        )
    }
}
