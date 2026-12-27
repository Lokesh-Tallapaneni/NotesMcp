package app.notesmcp.android.di

import android.content.Context
import android.content.SharedPreferences
import java.io.File

/**
 * Where one account's data lives on the phone. The first account keeps the names the app used when it had only one,
 * so an update finds its sign-in and data where they were; every other account has names of its own.
 */
class AccountFiles private constructor(
    val session: String,
    val database: String,
    /** The account's own settings file; null for the first account, whose choices sit in the phone's file. */
    private val settingsFile: String?,
    val settings: SharedPreferences?,
    val attachments: File,
    val exports: File
) {
    /** Deletes the lot, for an account that left the phone; the phone's own settings are not in [settingsFile]. */
    private fun delete(context: Context) {
        context.deleteDatabase(database)
        context.deleteSharedPreferences(session)
        settingsFile?.let(context::deleteSharedPreferences)
        attachments.deleteRecursively()
        exports.deleteRecursively()
    }

    companion object {
        private const val FIRST_DATABASE = "notesmcp.db"
        private val DATABASE = Regex("""notesmcp_(.+)\.db""")

        /** Deletes the files of accounts that left the phone: all that are not among [keep]. */
        fun deleteLeftOver(context: Context, keep: Set<String>) {
            context.databaseList()
                .mapNotNull { if (it == FIRST_DATABASE) FIRST else DATABASE.matchEntire(it)?.groupValues?.get(1) }
                .filterNot(keep::contains)
                .forEach { of(context, it).delete(context) }
        }

        /** The account a phone has before another is added. */
        const val FIRST = "main"

        fun of(context: Context, id: String): AccountFiles {
            if (id == FIRST) {
                return AccountFiles(
                    "notesmcp_session",
                    FIRST_DATABASE,
                    settingsFile = null,
                    settings = null,
                    File(context.cacheDir, "attachments"),
                    File(context.cacheDir, "exports")
                )
            }
            // Beside the first account's folders, not in them: signing out of it clears those whole.
            val cache = File(context.cacheDir, "accounts/$id")
            return AccountFiles(
                "notesmcp_session_$id",
                "notesmcp_$id.db",
                "settings_$id",
                context.getSharedPreferences("settings_$id", Context.MODE_PRIVATE),
                File(cache, "attachments"),
                File(cache, "exports")
            )
        }
    }
}
