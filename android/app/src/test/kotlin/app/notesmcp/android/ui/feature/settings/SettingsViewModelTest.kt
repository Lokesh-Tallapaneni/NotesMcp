package app.notesmcp.android.ui.feature.settings

import app.notesmcp.android.core.secure.StoredSession
import app.notesmcp.android.data.repository.ConnectFailure
import app.notesmcp.android.data.repository.ConnectOutcome
import app.notesmcp.android.data.repository.ConnectProgress
import app.notesmcp.android.data.repository.SessionRepository
import app.notesmcp.android.data.repository.SignInOutcome
import app.notesmcp.android.data.repository.SignOut
import app.notesmcp.android.domain.model.Account
import app.notesmcp.android.domain.model.KeyKind
import app.notesmcp.android.domain.model.KeyScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.launchIn
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class SettingsViewModelTest {
    private class FakeSession(initial: Account?) : SessionRepository {
        private val mutable = MutableStateFlow(initial)
        override val account: StateFlow<Account?> = mutable
        override val keyRejected: StateFlow<Boolean> = MutableStateFlow(false)

        override suspend fun signIn(
            addressInput: String,
            password: String,
            code: String,
            admin: Boolean,
            allowInsecure: Boolean
        ): SignInOutcome = SignInOutcome.Failed(ConnectFailure.Unknown)
        val order = mutableListOf<String>()

        override fun markKeyRejected() = Unit

        override suspend fun connect(
            a: String,
            k: String,
            i: Boolean,
            d: Boolean,
            p: ConnectProgress
        ): ConnectOutcome =
            error("not used")

        override suspend fun refreshIdentity() {}

        override fun replaceKey(session: StoredSession) = error("not used")

        override fun forget() {
            order += "forget"
            mutable.value = null
        }
    }

    private val account =
        Account("https://notes.example.com", "abcd1234", "Phone", KeyScope.WRITE, KeyKind.PERSON, "Asia/Kolkata")
    private lateinit var session: FakeSession
    private lateinit var viewModel: SettingsViewModel

    @Before
    fun setUp() {
        Dispatchers.setMain(StandardTestDispatcher())
        session = FakeSession(account)
        viewModel =
            SettingsViewModel(
                session,
                SignOut(session, Mutex()) {
                    session.order += "wipe"
                },
                deviceTimezone = { "Europe/London" }
            )
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    private fun TestScope.observe(): () -> SettingsUiState {
        viewModel.state.onEach { }.launchIn(backgroundScope)
        runCurrent()
        return { viewModel.state.value }
    }

    @Test
    fun `the sign out question knows when the server cannot be reached`() = runTest {
        val online = MutableStateFlow(true)
        viewModel = SettingsViewModel(session, SignOut(session, Mutex()) { }, { "Europe/London" }, online = online)
        val state = observe()
        assertFalse(state().offline)
        online.value = false
        runCurrent()
        assertTrue(state().offline)
    }

    @Test
    fun `shows the account and the time zone difference`() = runTest {
        val state = observe()
        assertEquals(account, state().account)
        assertEquals(TimezoneMismatch("Asia/Kolkata", "Europe/London"), state().timezoneMismatch)
    }

    @Test
    fun `no notice when the zones match or the server does not say`() = runTest {
        session = FakeSession(account.copy(serverTimezone = "Europe/London"))
        viewModel = SettingsViewModel(session, SignOut(session, Mutex()) { }, deviceTimezone = { "Europe/London" })
        assertNull(observe()().timezoneMismatch)
        session = FakeSession(account.copy(serverTimezone = null))
        viewModel = SettingsViewModel(session, SignOut(session, Mutex()) { }, deviceTimezone = { "Europe/London" })
        assertNull(observe()().timezoneMismatch)
    }

    @Test
    fun `signing out asks first and can be cancelled`() = runTest {
        val state = observe()
        viewModel.onEvent(SettingsUiEvent.AskSignOut)
        runCurrent()
        assertTrue(state().confirmingSignOut)
        viewModel.onEvent(SettingsUiEvent.DismissSignOut)
        runCurrent()
        assertFalse(state().confirmingSignOut)
        assertTrue(session.order.isEmpty())
    }

    @Test
    fun `confirming wipes the data before forgetting the key`() = runTest {
        val state = observe()
        viewModel.onEvent(SettingsUiEvent.AskSignOut)
        viewModel.onEvent(SettingsUiEvent.ConfirmSignOut)
        runCurrent()
        assertEquals(listOf("wipe", "forget"), session.order)
        assertNull(state().account)
        assertFalse(state().confirmingSignOut)
    }

    @Test
    fun `an agent style key shows the notice flag`() = runTest {
        session = FakeSession(account.copy(kind = null))
        viewModel = SettingsViewModel(session, SignOut(session, Mutex()) { }, deviceTimezone = { "Asia/Kolkata" })
        assertTrue(observe()().account?.treatedAsAgent == true)
    }
}
