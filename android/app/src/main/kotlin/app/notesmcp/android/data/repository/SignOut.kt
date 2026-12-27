package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.model.Account
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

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
 * Signing out ends the key on the server ([endKey]), then wipes the local database so two servers' data never
 * mix (spec 5.3) and forgets the key. The wipe runs before forgetting: if it fails the key is kept here and the
 * user can try again, rather than leaving one server's data behind a different sign-in; a key ended on the
 * first try reads as ended then. All of it runs holding [accountWork], which background checks also hold, so a
 * check either ends before the wipe or starts after the key is gone.
 */
class SignOut(
    private val session: SessionRepository,
    private val accountWork: Mutex,
    private val endKey: suspend () -> AppResult<Unit> = { AppResult.Success(Unit) },
    /** Runs once signed out, told who that was and whether the key still works on the server. */
    private val signedOut: suspend (was: Account?, keyLeftWorking: Boolean) -> Unit = { _, _ -> },
    private val wiper: LocalDataWiper
) {
    private val leftWorking = MutableStateFlow(false)

    /** True after a sign-out that could not reach the server: the key works until it is revoked on the web. */
    val keyLeftWorking: StateFlow<Boolean> = leftWorking.asStateFlow()

    private val mutableLeaving = MutableStateFlow(false)

    /** True from forgetting the key until [signedOut] is done: the account is about to leave the phone. */
    val leaving: StateFlow<Boolean> = mutableLeaving.asStateFlow()

    /** Not cancellable: with the key ended on the server, stopping half way would leave the data on the phone. */
    suspend operator fun invoke() = withContext(NonCancellable) {
        val was = session.account.value
        try {
            accountWork.withLock {
                val ended = endKey()
                wiper.wipe()
                mutableLeaving.value = true
                session.forget()
                leftWorking.value = ended is AppResult.Failure && !ended.error.meansKeyGone()
            }
            signedOut(was, leftWorking.value)
        } finally {
            mutableLeaving.value = false
        }
    }
}

/** The server no longer knows the key: an earlier sign-out ended it, or it was revoked on the web. */
private fun AppError.meansKeyGone(): Boolean = this == AppError.Unauthorized || this == AppError.NotFound
