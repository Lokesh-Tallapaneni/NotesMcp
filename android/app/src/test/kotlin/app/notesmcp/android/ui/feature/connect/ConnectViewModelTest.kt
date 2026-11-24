package app.notesmcp.android.ui.feature.connect

import app.notesmcp.android.data.repository.ConnectFailure
import app.notesmcp.android.data.repository.ConnectOutcome
import app.notesmcp.android.data.repository.ConnectProgress
import app.notesmcp.android.data.repository.ConnectStep
import app.notesmcp.android.data.repository.SessionRepository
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
            lastAllowInsecure = allowInsecure
            return script(progress)
        }

        override suspend fun refreshIdentity() {}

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
}
