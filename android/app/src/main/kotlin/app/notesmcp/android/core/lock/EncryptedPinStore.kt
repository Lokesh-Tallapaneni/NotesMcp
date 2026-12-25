package app.notesmcp.android.core.lock

import android.content.Context
import app.notesmcp.android.core.logging.AppLog
import app.notesmcp.android.core.secure.EncryptedPrefs
import java.io.IOException

private const val PIN_FILE = "app_pin_secure"
private const val OLD_PIN_FILE = "app_pin"

/**
 * The app PIN's record in [EncryptedPrefs], so guessing it needs this phone's Keystore and its wrong-try count
 * cannot be edited in the file. A record kept in plain preferences by an earlier version moves here once.
 */
class EncryptedPinStore(private val context: Context) : PinStore {
    private val store: PinStore by lazy {
        pinStoreAfterMove(
            old = SharedPrefsPinStore(context.getSharedPreferences(OLD_PIN_FILE, Context.MODE_PRIVATE)),
            secure = SharedPrefsPinStore(EncryptedPrefs.open(context, PIN_FILE)),
            dropOld = { context.deleteSharedPreferences(OLD_PIN_FILE) }
        )
    }

    override fun read(): PinRecord? = store.read()

    override fun write(record: PinRecord?) = store.write(record)
}

/**
 * Moves a record kept by an earlier version from [old] into [secure] and answers the store to use. When the move
 * cannot be saved, [old] keeps its record and is the store until a later start moves it: an empty [secure] would
 * read as no PIN and open the app.
 */
internal fun pinStoreAfterMove(old: PinStore, secure: PinStore, dropOld: () -> Unit): PinStore {
    val record = old.read() ?: return secure
    try {
        if (secure.read() == null) secure.write(record)
    } catch (e: IOException) {
        AppLog.error("the app PIN could not be moved; the old record still guards the app", e)
        return old
    }
    dropOld()
    return secure
}
