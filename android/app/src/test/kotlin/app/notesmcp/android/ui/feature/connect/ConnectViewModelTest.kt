package app.notesmcp.android.ui.feature.connect

import app.notesmcp.android.core.secure.StoredSession
import app.notesmcp.android.data.repository.ConnectFailure
import app.notesmcp.android.data.repository.ConnectOutcome
import app.notesmcp.android.data.repository.ConnectProgress
import app.notesmcp.android.data.repository.ConnectStep
import app.notesmcp.android.data.repository.SessionRepository
import app.notesmcp.android.data.repository.SignInOutcome
import app.notesmcp.android.domain.address.AddressResult
import app.notesmcp.android.domain.model.Account
import app.notesmcp.android.domain.model.KeyKind
import app.notesmcp.android.domain.model.KeyScope
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class ConnectViewModelTest {
    private class FakeSession : SessionRepository {
        override val account: StateFlow<Account?> = MutableStateFlow(null)
        override val keyRejected: StateFlow<Boolean> = MutableStateFlow(false)
        var calls = 0
        var script: suspend (ConnectProgress) -> ConnectOutcome = { ConnectOutcome.Failed(ConnectFailure.Unknown) }
        var lastAllowInsecure = false
        val discards = mutableListOf<Boolean>()
        val keysUsed = mutableListOf<String>()
        var signIns = 0
        var lastAdmin = false
        var signInScript: () -> SignInOutcome = { SignInOutcome.Key("nmcp_new.key") }

        override suspend fun signIn(
            addressInput: String,
            password: String,
            code: String,
            admin: Boolean,
            allowInsecure: Boolean
        ): SignInOutcome {
            signIns++
            lastAdmin = admin
            return signInScript()
        }

        override fun markKeyRejected() = Unit

        override suspend fun connect(
            addressInput: String,
            apiKey: String,
            allowInsecure: Boolean,
            discardUnsent: Boolean,
            progress: ConnectProgress
        ): ConnectOutcome {
            calls++
            discards += discardUnsent
            keysUsed += apiKey
            lastAllowInsecure = allowInsecure
            return script(progress)
        }

        override suspend fun refreshIdentity() {}

        override fun replaceKey(session: StoredSession) = error("not used")

        override fun forget() = Unit
    }

    private val session = FakeSession()
    private lateinit var viewModel: ConnectViewModel
    private val account = Account("https://x", "p", null, KeyScope.WRITE, KeyKind.PERSON, null)

    @Before
    fun setUp() {
        Dispatchers.setMain(StandardTestDispatcher())
        viewModel = ConnectViewModel(session)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    private fun fill(address: String = "notes.example.com", key: String = "nmcp_a.b") {
        viewModel.onEvent(ConnectUiEvent.AddressChanged(address))
        viewModel.onEvent(ConnectUiEvent.KeyChanged(key))
    }

    private fun statuses() = viewModel.state.value.steps.map { it.status }

    @Test
    fun `starts with the given address and pending steps`() {
        val prefilled = ConnectViewModel(session, "https://old.example.com")
        assertEquals("https://old.example.com", prefilled.state.value.address)
        assertFalse(prefilled.state.value.showSteps)
    }

    @Test
    fun `blank fields are flagged and nothing is sent`() = runTest {
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        assertTrue(viewModel.state.value.addressMissing)
        assertTrue(viewModel.state.value.keyMissing)
        assertEquals(0, session.calls)
    }

    @Test
    fun `typing clears the flags`() = runTest {
        viewModel.onEvent(ConnectUiEvent.Submit)
        fill()
        assertFalse(viewModel.state.value.addressMissing)
        assertFalse(viewModel.state.value.keyMissing)
    }

    @Test
    fun `steps tick off one by one while connecting`() = runTest {
        val gate = CompletableDeferred<Unit>()
        session.script = { progress ->
            progress.onStepDone(ConnectStep.REACHABLE)
            progress.onStepDone(ConnectStep.KEY)
            gate.await()
            ConnectOutcome.Connected(account)
        }
        fill()
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        assertTrue(viewModel.state.value.working)
        assertEquals(
            listOf(StepStatus.DONE, StepStatus.DONE, StepStatus.RUNNING, StepStatus.PENDING),
            statuses()
        )
        gate.complete(Unit)
        runCurrent()
        assertFalse(viewModel.state.value.working)
    }

    @Test
    fun `a rejected key fails the step that was running`() = runTest {
        session.script = { progress ->
            progress.onStepDone(ConnectStep.REACHABLE)
            ConnectOutcome.Failed(ConnectFailure.KeyRejected)
        }
        fill()
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        assertEquals(ConnectFailure.KeyRejected, viewModel.state.value.failure)
        assertEquals(
            listOf(StepStatus.DONE, StepStatus.FAILED, StepStatus.PENDING, StepStatus.PENDING),
            statuses()
        )
        assertFalse(viewModel.state.value.working)
        assertEquals("nmcp_a.b", viewModel.state.value.key)
    }

    @Test
    fun `a bad address shows its reason without failing a step`() = runTest {
        session.script = { ConnectOutcome.Failed(ConnectFailure.BadAddress(AddressResult.Reason.MALFORMED)) }
        fill(address = "not a url")
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        assertTrue(statuses().all { it == StepStatus.PENDING })
        assertFalse(viewModel.state.value.showSteps)
    }

    @Test
    fun `plain http to a public host offers the override`() = runTest {
        session.script = {
            ConnectOutcome.Failed(ConnectFailure.BadAddress(AddressResult.Reason.PLAIN_HTTP_PUBLIC))
        }
        fill(address = "http://notes.example.com")
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        assertTrue(viewModel.state.value.offerInsecureOverride)
        viewModel.onEvent(ConnectUiEvent.AllowInsecureChanged(true))
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        assertTrue(session.lastAllowInsecure)
    }

    @Test
    fun `the override is not offered for other failures`() = runTest {
        session.script = { ConnectOutcome.Failed(ConnectFailure.Unreachable) }
        fill()
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        assertFalse(viewModel.state.value.offerInsecureOverride)
    }

    @Test
    fun `a second tap while working is ignored`() = runTest {
        val gate = CompletableDeferred<Unit>()
        session.script = {
            gate.await()
            ConnectOutcome.Connected(account)
        }
        fill()
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        assertEquals(1, session.calls)
        gate.complete(Unit)
    }

    @Test
    fun `editing a field clears the failure so it can be retried`() = runTest {
        session.script = { ConnectOutcome.Failed(ConnectFailure.KeyRejected) }
        fill()
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        viewModel.onEvent(ConnectUiEvent.KeyChanged("nmcp_new.key"))
        assertEquals(null, viewModel.state.value.failure)
    }

    @Test
    fun `unsent actions on another server are only wiped after the user agrees`() = runTest {
        session.script = { ConnectOutcome.ConfirmDiscard(3) }
        fill()
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        assertEquals(3, viewModel.state.value.confirmDiscard)
        assertFalse(viewModel.state.value.working)
        session.script = { ConnectOutcome.Connected(account) }
        viewModel.onEvent(ConnectUiEvent.ConfirmDiscard)
        runCurrent()
        assertEquals(listOf(false, true), session.discards)
        assertEquals(null, viewModel.state.value.confirmDiscard)
    }

    @Test
    fun `cancelling keeps the unsent actions and does not connect again`() = runTest {
        session.script = { ConnectOutcome.ConfirmDiscard(1) }
        fill()
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        viewModel.onEvent(ConnectUiEvent.CancelDiscard)
        runCurrent()
        assertEquals(1, session.calls)
        assertEquals(listOf(false), session.discards)
        assertEquals(null, viewModel.state.value.confirmDiscard)
    }

    @Test
    fun `a connect link fills in the fields but does not connect`() = runTest {
        viewModel.onEvent(ConnectUiEvent.Prefill("https://notes.example.com", "nmcp_a.b"))
        runCurrent()
        assertEquals("https://notes.example.com", viewModel.state.value.address)
        assertEquals("nmcp_a.b", viewModel.state.value.key)
        assertEquals(0, session.calls)
    }

    @Test
    fun `a code scanned in the app connects at once`() = runTest {
        viewModel.onEvent(ConnectUiEvent.Prefill("https://notes.example.com", "nmcp_a.b", connectNow = true))
        runCurrent()
        assertEquals(1, session.calls)
        assertEquals("https://notes.example.com", viewModel.state.value.address)
    }

    @Test
    fun `a scanned code without a key waits for the user`() = runTest {
        viewModel.onEvent(ConnectUiEvent.Prefill("https://notes.example.com", null, connectNow = true))
        runCurrent()
        assertEquals(0, session.calls)
    }

    @Test
    fun `a link without a key keeps what the user typed`() = runTest {
        fill(key = "nmcp_typed.key")
        viewModel.onEvent(ConnectUiEvent.Prefill(null, null))
        assertEquals("notes.example.com", viewModel.state.value.address)
        assertEquals("nmcp_typed.key", viewModel.state.value.key)
    }

    @Test
    fun `the key can be shown and hidden`() {
        assertFalse(viewModel.state.value.keyVisible)
        viewModel.onEvent(ConnectUiEvent.ToggleKeyVisible)
        assertTrue(viewModel.state.value.keyVisible)
    }

    private fun fillPassword(code: String = "123456") {
        viewModel.onEvent(ConnectUiEvent.UsePassword(true))
        viewModel.onEvent(ConnectUiEvent.AddressChanged("notes.example.com"))
        viewModel.onEvent(ConnectUiEvent.PasswordChanged("a-password-I-chose"))
        viewModel.onEvent(ConnectUiEvent.CodeChanged(code))
    }

    @Test
    fun `a password sign-in connects with the key the server made`() = runTest {
        session.script = { ConnectOutcome.Connected(account) }
        fillPassword()
        viewModel.onEvent(ConnectUiEvent.RunAgentsChanged(true))
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        assertEquals(1, session.signIns)
        assertTrue(session.lastAdmin)
        assertEquals(listOf("nmcp_new.key"), session.keysUsed)
        assertEquals("", viewModel.state.value.code)
    }

    @Test
    fun `a missing password or code is flagged and nothing is sent`() = runTest {
        viewModel.onEvent(ConnectUiEvent.UsePassword(true))
        viewModel.onEvent(ConnectUiEvent.AddressChanged("notes.example.com"))
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        assertTrue(viewModel.state.value.passwordMissing)
        assertTrue(viewModel.state.value.codeMissing)
        assertEquals(0, session.signIns)
    }

    @Test
    fun `a refused sign-in shows why and connects nothing`() = runTest {
        session.signInScript = { SignInOutcome.Failed(ConnectFailure.SignInRefused) }
        fillPassword()
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        assertEquals(ConnectFailure.SignInRefused, viewModel.state.value.failure)
        assertFalse(viewModel.state.value.working)
        assertEquals(0, session.calls)
        // No key was checked, so no step of the key check is shown as failed.
        assertFalse(viewModel.state.value.showSteps)
    }

    @Test
    fun `agreeing to discard reconnects with the same key and spends no second code`() = runTest {
        session.script = { ConnectOutcome.ConfirmDiscard(3) }
        fillPassword()
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        assertEquals(3, viewModel.state.value.confirmDiscard)
        session.script = { ConnectOutcome.Connected(account) }
        viewModel.onEvent(ConnectUiEvent.ConfirmDiscard)
        runCurrent()
        assertEquals(1, session.signIns)
        assertEquals(listOf("nmcp_new.key", "nmcp_new.key"), session.keysUsed)
        assertEquals(listOf(false, true), session.discards)
    }

    /** Sign in, then fail the connection test, so a key from the server is kept for a retry. */
    private fun TestScope.signInThenFailTheTest() {
        session.script = { ConnectOutcome.Failed(ConnectFailure.Unknown) }
        fillPassword()
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        assertEquals(1, session.signIns)
    }

    @Test
    fun `asking to run agents after a failed test signs in again for a key that may`() = runTest {
        signInThenFailTheTest()
        viewModel.onEvent(ConnectUiEvent.RunAgentsChanged(true))
        viewModel.onEvent(ConnectUiEvent.CodeChanged("654321"))
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        assertEquals(2, session.signIns)
        assertTrue(session.lastAdmin)
    }

    @Test
    fun `a new password after a failed test signs in again`() = runTest {
        signInThenFailTheTest()
        viewModel.onEvent(ConnectUiEvent.PasswordChanged("another-password"))
        viewModel.onEvent(ConnectUiEvent.CodeChanged("654321"))
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        assertEquals(2, session.signIns)
    }

    @Test
    fun `an unchanged retry after a failed test reuses the key and spends no second code`() = runTest {
        signInThenFailTheTest()
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        assertEquals(1, session.signIns)
        assertEquals(listOf("nmcp_new.key", "nmcp_new.key"), session.keysUsed)
    }

    @Test
    fun `a link to another server never receives the key this one made`() = runTest {
        signInThenFailTheTest()
        viewModel.onEvent(ConnectUiEvent.Prefill("https://other.example.net", null))
        viewModel.onEvent(ConnectUiEvent.UsePassword(true))
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        assertEquals(listOf("nmcp_new.key"), session.keysUsed)
        assertTrue(viewModel.state.value.codeMissing)
    }

    @Test
    fun `a link to the same server keeps the key for the retry`() = runTest {
        signInThenFailTheTest()
        viewModel.onEvent(ConnectUiEvent.Prefill("notes.example.com", null))
        viewModel.onEvent(ConnectUiEvent.UsePassword(true))
        viewModel.onEvent(ConnectUiEvent.Submit)
        runCurrent()
        assertEquals(1, session.signIns)
        assertEquals(listOf("nmcp_new.key", "nmcp_new.key"), session.keysUsed)
    }

    @Test
    fun `a scanned code switches back to the key`() {
        viewModel.onEvent(ConnectUiEvent.UsePassword(true))
        viewModel.onEvent(ConnectUiEvent.Prefill("https://notes.example.com", "nmcp_a.b"))
        assertFalse(viewModel.state.value.usePassword)
        assertEquals("nmcp_a.b", viewModel.state.value.key)
    }
}
