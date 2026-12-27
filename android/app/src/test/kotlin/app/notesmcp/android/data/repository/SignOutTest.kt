package app.notesmcp.android.data.repository

import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.secure.StoredSession
import app.notesmcp.android.domain.model.Account
import app.notesmcp.android.domain.model.KeyKind
import app.notesmcp.android.domain.model.KeyScope
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.yield
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SignOutTest {
    private class Session : SessionRepository {
        override suspend fun signIn(
            addressInput: String,
            password: String,
            code: String,
            admin: Boolean,
            allowInsecure: Boolean
        ): SignInOutcome = SignInOutcome.Failed(ConnectFailure.Unknown)

        val order = mutableListOf<String>()
        override val account = MutableStateFlow<Account?>(
            Account("https://notes.example.com", "abcd1234", "Phone", KeyScope.WRITE, KeyKind.PERSON, "UTC")
        )
        override val keyRejected: StateFlow<Boolean> = MutableStateFlow(false)

        override fun markKeyRejected() = Unit

        override suspend fun connect(
            addressInput: String,
            apiKey: String,
            allowInsecure: Boolean,
            discardUnsent: Boolean,
            progress: ConnectProgress
        ): ConnectOutcome = error("not used")

        override suspend fun refreshIdentity() = Unit

        override fun replaceKey(session: StoredSession) = error("not used")

        override fun forget() {
            order += "forget"
            account.value = null
        }
    }

    private val session = Session()
    private val accountWork = Mutex()
    private val signOut = SignOut(session, accountWork) { session.order += "wipe" }

    /** What a background check does: under the lock, only while signed in, then it saves what it read. */
    private suspend fun check(release: CompletableDeferred<Unit>) = accountWork.withLock {
        if (session.account.value == null) return@withLock
        release.await()
        session.order += "check saved"
    }

    @Test
    fun `a check already running saves before the wipe, never into the wiped phone`() = runTest {
        val release = CompletableDeferred<Unit>()
        val running = launch { check(release) }
        yield()
        val leaving = launch { signOut() }
        yield()
        release.complete(Unit)
        running.join()
        leaving.join()
        assertEquals(listOf("check saved", "wipe", "forget"), session.order)
    }

    @Test
    fun `a check that starts during sign-out finds no account and saves nothing`() = runTest {
        val leaving = launch { signOut() }
        val late = launch { check(CompletableDeferred(Unit)) }
        leaving.join()
        late.join()
        assertEquals(listOf("wipe", "forget"), session.order)
    }

    private fun signOutAnswered(answer: AppResult<Unit>) = SignOut(
        session,
        accountWork,
        endKey = {
            session.order += "end key"
            answer
        }
    ) { session.order += "wipe" }

    @Test
    fun `signing out ends the key on the server before wiping the phone`() = runTest {
        val signOut = signOutAnswered(AppResult.Success(Unit))
        signOut()
        assertEquals(listOf("end key", "wipe", "forget"), session.order)
        assertFalse(signOut.keyLeftWorking.value)
    }

    @Test
    fun `leaving the screen while the server ends the key still wipes the phone`() = runTest {
        val answer = CompletableDeferred<Unit>()
        val signOut = SignOut(
            session,
            accountWork,
            endKey = {
                answer.await()
                AppResult.Success(Unit)
            }
        ) { session.order += "wipe" }
        val leaving = launch { signOut() }
        yield()
        leaving.cancel()
        answer.complete(Unit)
        leaving.join()
        assertEquals(listOf("wipe", "forget"), session.order)
    }

    @Test
    fun `the account is leaving until the phone let go of it`() = runTest {
        var whileLetGo = false
        lateinit var signOut: SignOut
        signOut = SignOut(session, accountWork, signedOut = { _, _ -> whileLetGo = signOut.leaving.value }) { }
        signOut()
        assertTrue(whileLetGo)
        assertFalse(signOut.leaving.value)
    }

    @Test
    fun `offline, the phone still signs out and says the key still works`() = runTest {
        val signOut = signOutAnswered(AppResult.Failure(AppError.Offline))
        signOut()
        assertEquals(null, session.account.value)
        assertTrue(signOut.keyLeftWorking.value)
    }

    @Test
    fun `a key the server no longer knows counts as ended`() = runTest {
        val signOut = signOutAnswered(AppResult.Failure(AppError.Unauthorized))
        signOut()
        assertFalse(signOut.keyLeftWorking.value)
    }
}
