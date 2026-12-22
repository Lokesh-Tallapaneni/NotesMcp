package app.notesmcp.android.core.lock

import android.content.SharedPreferences
import java.time.Instant

private const val KEY_HASH = "pin_hash"
private const val KEY_SALT = "pin_salt"
private const val KEY_WRONG = "pin_wrong_tries"
private const val KEY_WAIT = "pin_wait_until"

/** Keeps the app PIN's hash and wrong-try count in this phone's private preferences. */
class SharedPrefsPinStore(private val prefs: SharedPreferences) : PinStore {
    override fun read(): PinRecord? {
        val hash = prefs.getString(KEY_HASH, null) ?: return null
        val salt = prefs.getString(KEY_SALT, null) ?: return null
        val wait = prefs.getLong(KEY_WAIT, 0L).takeIf { it > 0L }?.let(Instant::ofEpochMilli)
        return PinRecord(hash, salt, prefs.getInt(KEY_WRONG, 0), wait)
    }

    override fun write(record: PinRecord?) {
        val edit = prefs.edit()
        if (record == null) {
            edit.clear()
        } else {
            edit.putString(KEY_HASH, record.hash)
                .putString(KEY_SALT, record.salt)
                .putInt(KEY_WRONG, record.wrongTries)
                .putLong(KEY_WAIT, record.waitUntil?.toEpochMilli() ?: 0L)
        }
        edit.commit()
    }
}
