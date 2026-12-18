package app.notesmcp.android.core.lock

import android.content.Context
import app.notesmcp.android.core.secure.EncryptedPrefs

private const val PIN_FILE = "app_pin_secure"
private const val OLD_PIN_FILE = "app_pin"

/**
 * The app PIN's record in [EncryptedPrefs], so guessing it needs this phone's Keystore and its wrong-try count
 * cannot be edited in the file. A record kept in plain preferences by an earlier version moves here once.
 */
class EncryptedPinStore(private val context: Context) : PinStore {
    private val store: PinStore by lazy {
        val secure = SharedPrefsPinStore(EncryptedPrefs.open(context, PIN_FILE))
        moveOldRecord(secure)
        secure
    }

    override fun read(): PinRecord? = store.read()

    override fun write(record: PinRecord?) = store.write(record)

    private fun moveOldRecord(secure: PinStore) {
        val old = SharedPrefsPinStore(context.getSharedPreferences(OLD_PIN_FILE, Context.MODE_PRIVATE))
        val record = old.read() ?: return
        if (secure.read() == null) secure.write(record)
        context.deleteSharedPreferences(OLD_PIN_FILE)
    }
}
