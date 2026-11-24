package app.notesmcp.android.core.logging

import android.util.Log

/** The only place the app logs. Messages must never contain keys, tokens or user content. */
object AppLog {
    private const val TAG = "NotesMCP"

    fun debug(message: String) {
        Log.d(TAG, message)
    }

    fun warn(message: String) {
        Log.w(TAG, message)
    }

    fun error(message: String, cause: Throwable? = null) {
        Log.e(TAG, message, cause)
    }
}
