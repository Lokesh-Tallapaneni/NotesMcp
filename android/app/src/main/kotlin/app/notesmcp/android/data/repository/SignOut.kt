package app.notesmcp.android.data.repository

import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/** Deletes everything downloaded or queued for the signed-in server. */
fun interface LocalDataWiper {
    suspend fun wipe()
}

/**
 * Every place the phone keeps the signed-in server's data, cleared on sign-out. Each step is a function so the
 * list can be tested without a device; adding a store of server data means adding it here.
 */
class DeviceDataWiper(
    private val clearDatabase: suspend () -> Unit,
    private val clearAttachments: suspend () -> Unit,
    private val clearExports: suspend () -> Unit,
    private val clearRecents: () -> Unit,
    private val clearReminders: () -> Unit
) : LocalDataWiper {
    override suspend fun wipe() {
        clearDatabase()
        clearAttachments()
        // A shared chat export is the old server's conversation.
        clearExports()
        // What the last person searched for must not greet the next one.
        clearRecents()
        // A reminder already on screen names the old server's task, and its Done button would act on the new one.
        clearReminders()
    }
}

/**
 * Signing out forgets the key and wipes the local database so two servers' data never mix (spec 5.3).
 * The wipe runs first: if it fails the key is kept and the user can try again, rather than leaving
 * one server's data behind a different sign-in. Both run holding [accountWork], which background checks also
 * hold, so a check either ends before the wipe or starts after the key is gone.
 */
class SignOut(
    private val session: SessionRepository,
    private val accountWork: Mutex,
    private val wiper: LocalDataWiper
) {
    suspend operator fun invoke() {
        accountWork.withLock {
            wiper.wipe()
            session.forget()
        }
    }
}
