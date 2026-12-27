package app.notesmcp.android.data.repository

import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.secure.SecureStore
import app.notesmcp.android.core.secure.StoredSession
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Fixtures
import app.notesmcp.android.data.remote.KeyApi
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.domain.address.AddressResult
import app.notesmcp.android.domain.model.KeyKind
import app.notesmcp.android.domain.model.KeyScope
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.test.runTest
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class SessionRepositoryTest {
    private class MemoryStore(var session: StoredSession? = null) : SecureStore {
        override fun read() = session

        override fun save(session: StoredSession) {
            this.session = session
        }

        override fun clear() {
            session = null
        }
    }

    private lateinit var server: MockWebServer
    private val routes = mutableMapOf<String, MockResponse>()
    private val store = MemoryStore()
    private var wipes = 0
    private var unsent = 0
    private val steps = mutableListOf<ConnectStep>()

    private val dispatchers = object : AppDispatchers {
        override val main: CoroutineDispatcher = Dispatchers.Unconfined
        override val io: CoroutineDispatcher = Dispatchers.Unconfined
        override val default: CoroutineDispatcher = Dispatchers.Unconfined
    }

    private fun baseUrl() = "http://127.0.0.1:${server.port}"

    private fun json(body: String) = MockResponse().setResponseCode(200).setBody(body)

    /** Whether another account on the phone is on the server that answers. */
    private var taken = false

    private fun repository(): SessionRepository = DefaultSessionRepository(
        store = store,
        candidateApi = CandidateApiFactory { NotesApi(ApiClient(OkHttpClient(), it, dispatchers)) },
        wiper = { wipes++ },
        unsentActions = { unsent },
        takenByAnother = { taken },
        namePhone = { KeyApi(ApiClient(OkHttpClient(), it, dispatchers)).nameOwnKey("Pixel 8") }
    )

    private val names = mutableListOf<String>()
    private var whenAsked: (String?) -> Unit = {}

    private fun healthyServer() {
        routes["/healthz"] = json("""{"status":"ok"}""")
        routes["/api/v1/health"] = json(Fixtures.load("health_api"))
        routes["/api/v1/messages/peers/me"] = json(
            """{"prefix":"abcd1234","display_name":"Phone","registered":true,"scope":"write","kind":"person"}"""
        )
        routes["/api/ui/nav/counts"] = json(
            """{"inbox":0,"tasks":0,"notes":0,"today":0,"sources_attention":0,"timezone":"Asia/Kolkata"}"""
        )
    }

    @Before
    fun setUp() {
        server = MockWebServer()
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                whenAsked(request.path?.substringBefore('?'))
                if (request.method == "PATCH") names += "${request.path} ${request.body.readUtf8()}"
                return routes[request.path?.substringBefore('?')] ?: MockResponse().setResponseCode(404)
            }
        }
        server.start()
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    private suspend fun connect(key: String = "nmcp_abcd1234.secret", allowInsecure: Boolean = false) =
        repository().connect(baseUrl(), key, allowInsecure) { steps += it }

    @Test
    fun `a good person key connects and is stored`() = runTest {
        healthyServer()
        val outcome = connect()
        val account = (outcome as ConnectOutcome.Connected).account
        assertEquals("abcd1234", account.prefix)
        assertEquals(KeyScope.WRITE, account.scope)
        assertEquals(KeyKind.PERSON, account.kind)
        assertEquals("Asia/Kolkata", account.serverTimezone)
        assertEquals(ConnectStep.entries, steps)
        assertEquals("nmcp_abcd1234.secret", store.session?.apiKey)
    }

    @Test
    fun `connecting tells the server what this phone is called, once`() = runTest {
        healthyServer()
        routes["/api/v1/api-keys/current"] = MockResponse().setResponseCode(204)
        val repository = repository()
        repository.connect(baseUrl(), "nmcp_abcd1234.secret", false) { steps += it }
        repository.refreshIdentity()
        assertEquals(listOf("""/api/v1/api-keys/current {"device_name":"Pixel 8"}"""), names)
    }

    @Test
    fun `a name the server did not take leaves the phone connected and is sent again`() = runTest {
        healthyServer()
        val repository = repository()
        val outcome = repository.connect(baseUrl(), "nmcp_abcd1234.secret", false) { steps += it }
        assertTrue(outcome is ConnectOutcome.Connected)
        repository.refreshIdentity()
        assertEquals(2, names.size)
    }

    @Test
    fun `signing out while a refresh waits for the server stays signed out`() = runTest {
        healthyServer()
        val repository = repository()
        repository.connect(baseUrl(), "nmcp_abcd1234.secret", false) { steps += it }
        whenAsked = { path -> if (path == "/api/v1/messages/peers/me") repository.forget() }
        repository.refreshIdentity()
        assertNull(repository.account.value)
        assertNull(store.session)
    }

    @Test
    fun `a key that replaced another is named too`() = runTest {
        healthyServer()
        routes["/api/v1/api-keys/current"] = MockResponse().setResponseCode(204)
        val repository = repository()
        repository.connect(baseUrl(), "nmcp_abcd1234.secret", false) { steps += it }
        repository.replaceKey(checkNotNull(store.session).copy(apiKey = "nmcp_efgh5678.secret"))
        repository.refreshIdentity()
        assertEquals(2, names.size)
    }

    @Test
    fun `a key the server refuses is not named`() = runTest {
        healthyServer()
        routes["/api/v1/health"] = MockResponse().setResponseCode(401).setBody(Fixtures.load("error_401_revoked_key"))
        connect()
        assertEquals(emptyList<String>(), names)
    }

    @Test
    fun `the idempotency window the server reports is kept with the account`() = runTest {
        healthyServer()
        routes["/api/v1/health"] = json(
            """{"status":"ready","database":"ok","sources":{},"not_configured":[],"idempotency_ttl_days":30}"""
        )
        val account = (connect() as ConnectOutcome.Connected).account
        assertEquals(30, account.idempotencyDays)
        assertEquals(30, store.session?.idempotencyDays)
    }

    @Test
    fun `a server that does not report a window leaves it unknown`() = runTest {
        healthyServer()
        val account = (connect() as ConnectOutcome.Connected).account
        assertNull(account.idempotencyDays)
        assertNull(store.session?.idempotencyDays)
    }

    @Test
    fun `a scope the server changed after sign in is picked up by a refresh`() = runTest {
        healthyServer()
        val repository = repository()
        repository.connect(baseUrl(), "nmcp_abcd1234.secret", false) { steps += it }
        assertEquals(KeyScope.WRITE, repository.account.value?.scope)
        routes["/api/v1/messages/peers/me"] = json(
            """{"prefix":"abcd1234","display_name":"Phone","registered":true,"scope":"read","kind":"person"}"""
        )
        repository.refreshIdentity()
        assertEquals(KeyScope.READ, repository.account.value?.scope)
        assertEquals("READ", store.session?.scope)
    }

    @Test
    fun `a refresh that finds the key refused marks it rejected and keeps the account`() = runTest {
        healthyServer()
        val repository = repository()
        repository.connect(baseUrl(), "nmcp_abcd1234.secret", false) { steps += it }
        routes["/api/v1/health"] = MockResponse().setResponseCode(401).setBody(Fixtures.load("error_401_revoked_key"))
        repository.refreshIdentity()
        assertTrue(repository.keyRejected.value)
        assertEquals(KeyScope.WRITE, repository.account.value?.scope)
    }

    @Test
    fun `a refresh while the server cannot be reached changes nothing`() = runTest {
        healthyServer()
        val repository = repository()
        repository.connect(baseUrl(), "nmcp_abcd1234.secret", false) { steps += it }
        server.shutdown()
        repository.refreshIdentity()
        assertFalse(repository.keyRejected.value)
        assertEquals(KeyScope.WRITE, repository.account.value?.scope)
    }

    @Test
    fun `a refresh with nobody signed in does nothing`() = runTest {
        repository().refreshIdentity()
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `a server that does not report kind connects with unknown kind`() = runTest {
        healthyServer()
        routes["/api/v1/messages/peers/me"] = json("""{"prefix":"abcd1234","display_name":null,"registered":false}""")
        routes["/api/v1/api-keys/connected"] = json(
            """{"items":[{"prefix":"zzzz","scope":"admin"},{"prefix":"abcd1234","label":"Phone","scope":"read"}]}"""
        )
        val account = (connect() as ConnectOutcome.Connected).account
        assertNull(account.kind)
        assertTrue(account.treatedAsAgent)
        assertEquals(KeyScope.READ, account.scope)
        assertFalse(account.canWrite)
    }

    @Test
    fun `scope stays unknown when the fallback list does not have the key`() = runTest {
        healthyServer()
        routes["/api/v1/messages/peers/me"] = json("""{"prefix":"abcd1234"}""")
        routes["/api/v1/api-keys/connected"] = json("""{"items":[]}""")
        val account = (connect() as ConnectOutcome.Connected).account
        assertNull(account.scope)
        assertFalse(account.canWrite)
    }

    @Test
    fun `an agent key is refused and nothing is stored`() = runTest {
        healthyServer()
        routes["/api/v1/messages/peers/me"] = json("""{"prefix":"abcd1234","scope":"write","kind":"agent"}""")
        val outcome = connect()
        assertEquals(ConnectOutcome.Failed(ConnectFailure.AgentKey), outcome)
        assertNull(store.session)
    }

    @Test
    fun `a rejected key stops at the key step and stores nothing`() = runTest {
        healthyServer()
        routes["/api/v1/health"] = MockResponse().setResponseCode(401).setBody(Fixtures.load("error_401_invalid_key"))
        assertEquals(ConnectOutcome.Failed(ConnectFailure.KeyRejected), connect())
        assertEquals(listOf(ConnectStep.REACHABLE), steps)
        assertNull(store.session)
    }

    @Test
    fun `a page that is not NotesMCP is reported as such`() = runTest {
        healthyServer()
        routes["/api/v1/health"] = json("<html><body>Welcome to nginx</body></html>")
        assertEquals(ConnectOutcome.Failed(ConnectFailure.NotNotesMcp), connect())
    }

    @Test
    fun `a 200 json without the NotesMCP fields is not NotesMCP`() = runTest {
        healthyServer()
        routes["/api/v1/health"] = json("""{"status":"ok"}""")
        assertEquals(ConnectOutcome.Failed(ConnectFailure.NotNotesMcp), connect())
    }

    @Test
    fun `an unknown route is not NotesMCP`() = runTest {
        routes["/healthz"] = json("""{"status":"ok"}""")
        assertEquals(ConnectOutcome.Failed(ConnectFailure.NotNotesMcp), connect())
    }

    @Test
    fun `an unreachable server stops at the first step`() = runTest {
        server.shutdown()
        assertEquals(ConnectOutcome.Failed(ConnectFailure.Unreachable), connect())
        assertTrue(steps.isEmpty())
    }

    @Test
    fun `a rate limited server asks the user to wait`() = runTest {
        routes["/healthz"] =
            MockResponse().setResponseCode(429).setBody("Too Many Requests").addHeader("Retry-After", "12")
        assertEquals(ConnectOutcome.Failed(ConnectFailure.RateLimited(12)), connect())
    }

    @Test
    fun `a bad address never touches the network`() = runTest {
        val outcome = repository().connect("not a url", "key", false) { steps += it }
        assertEquals(
            ConnectFailure.BadAddress(AddressResult.Reason.MALFORMED),
            (outcome as ConnectOutcome.Failed).failure
        )
        assertEquals(0, server.requestCount)
    }

    @Test
    fun `plain http to a public host is refused until the user accepts the risk`() = runTest {
        val outcome = repository().connect("http://notes.example.com", "key", false) { steps += it }
        assertEquals(
            ConnectFailure.BadAddress(AddressResult.Reason.PLAIN_HTTP_PUBLIC),
            (outcome as ConnectOutcome.Failed).failure
        )
    }

    @Test
    fun `signing in to a different server wipes the old data first`() = runTest {
        healthyServer()
        store.session = StoredSession("https://old.example.com", "k", "p", null, "write", "person", null, false)
        val repository = repository()
        repository.connect(baseUrl(), "nmcp_abcd1234.secret", false) { }
        assertEquals(1, wipes)
    }

    @Test
    fun `signing in again to the same server keeps the data`() = runTest {
        healthyServer()
        val url = baseUrl()
        store.session = StoredSession(url, "old", "abcd1234", null, "write", "person", null, false)
        val repository = repository()
        repository.markKeyRejected()
        assertTrue(repository.keyRejected.value)
        repository.connect(url, "nmcp_abcd1234.new", false) { }
        assertEquals(0, wipes)
        assertFalse(repository.keyRejected.value)
        assertEquals("nmcp_abcd1234.new", store.session?.apiKey)
    }

    private fun stored(url: String, instanceId: String?) =
        StoredSession(url, "k", "abcd1234", null, "write", "person", null, false, instanceId = instanceId)

    private fun serverWithId(id: String?) {
        healthyServer()
        routes["/healthz"] = json(if (id == null) """{"status":"ok"}""" else """{"status":"ok","instance_id":"$id"}""")
    }

    @Test
    fun `the server's instance id is kept with the account`() = runTest {
        serverWithId("srv-1")
        assertEquals("srv-1", (connect() as ConnectOutcome.Connected).account.instanceId)
        assertEquals("srv-1", store.session?.instanceId)
    }

    @Test
    fun `the same server under a new address keeps the queue and the saved copies`() = runTest {
        serverWithId("srv-1")
        store.session = stored("http://203.0.113.7:8767", "srv-1")
        unsent = 2
        val outcome = connect()
        assertTrue(outcome is ConnectOutcome.Connected)
        assertEquals(0, wipes)
        assertEquals(baseUrl(), store.session?.serverUrl)
    }

    @Test
    fun `signing in again to the server of another account changes nothing`() = runTest {
        serverWithId("srv-2")
        store.session = stored("https://old.example.com", "srv-1")
        taken = true
        assertEquals(ConnectOutcome.Failed(ConnectFailure.AlreadyHere), connect())
        assertEquals(0, wipes)
        assertEquals("https://old.example.com", store.session?.serverUrl)
    }

    @Test
    fun `signing in again to the account's own server works`() = runTest {
        serverWithId("srv-1")
        store.session = stored(baseUrl(), "srv-1")
        taken = true
        assertTrue(connect() is ConnectOutcome.Connected)
    }

    @Test
    fun `another server with unsent actions asks first and changes nothing`() = runTest {
        serverWithId("srv-2")
        store.session = stored("https://old.example.com", "srv-1")
        unsent = 2
        assertEquals(ConnectOutcome.ConfirmDiscard(2), connect())
        assertEquals(0, wipes)
        assertEquals("https://old.example.com", store.session?.serverUrl)
    }

    @Test
    fun `an unknown instance id with unsent actions asks first`() = runTest {
        serverWithId(null)
        store.session = stored("https://old.example.com", null)
        unsent = 1
        assertEquals(ConnectOutcome.ConfirmDiscard(1), connect())
        assertEquals(0, wipes)
    }

    @Test
    fun `the same address answered by a reinstalled server wipes the old copies`() = runTest {
        serverWithId("srv-2")
        store.session = stored(baseUrl(), "srv-1")
        connect()
        assertEquals(1, wipes)
    }

    @Test
    fun `the same address with no ids to compare keeps the data`() = runTest {
        serverWithId(null)
        store.session = stored(baseUrl(), null)
        connect()
        assertEquals(0, wipes)
    }

    @Test
    fun `a matching id is not trusted when the old session never had one`() = runTest {
        serverWithId("srv-1")
        store.session = stored("https://old.example.com", null)
        unsent = 1
        assertEquals(ConnectOutcome.ConfirmDiscard(1), connect())
    }

    @Test
    fun `once the user agrees the unsent actions are wiped with the old data`() = runTest {
        serverWithId("srv-2")
        store.session = stored("https://old.example.com", "srv-1")
        unsent = 2
        val outcome = repository().connect(baseUrl(), "nmcp_abcd1234.secret", false, discardUnsent = true) { }
        assertTrue(outcome is ConnectOutcome.Connected)
        assertEquals(1, wipes)
        assertEquals(baseUrl(), store.session?.serverUrl)
    }

    @Test
    fun `copies left without a session are never handed to the server signed in to`() = runTest {
        serverWithId("srv-2")
        unsent = 1
        assertEquals(ConnectOutcome.ConfirmDiscard(1), connect())
        assertEquals(null, store.session)
        unsent = 0
        serverWithId("srv-2")
        assertTrue(connect() is ConnectOutcome.Connected)
        assertEquals(1, wipes)
    }

    @Test
    fun `another server with nothing queued is wiped without asking`() = runTest {
        serverWithId("srv-2")
        store.session = stored("https://old.example.com", "srv-1")
        assertTrue(connect() is ConnectOutcome.Connected)
        assertEquals(1, wipes)
    }

    @Test
    fun `key rejected is only recorded when signed in`() = runTest {
        val repository = repository()
        repository.markKeyRejected()
        assertFalse(repository.keyRejected.value)
    }

    @Test
    fun `forget clears the store and the flags`() = runTest {
        healthyServer()
        val repository = repository()
        repository.connect(baseUrl(), "nmcp_abcd1234.secret", false) { }
        repository.markKeyRejected()
        repository.forget()
        assertNull(store.session)
        assertNull(repository.account.value)
        assertFalse(repository.keyRejected.value)
    }

    @Test
    fun `the stored session never prints the key`() {
        val session = StoredSession("https://x", "nmcp_secret.value", "p", null, "write", "person", null, false)
        assertFalse(session.toString().contains("secret"))
        assertNotNull(session.toString())
    }

    @Test
    fun `the key is sent trimmed`() = runTest {
        healthyServer()
        connect(key = "  nmcp_abcd1234.secret \n")
        assertEquals("nmcp_abcd1234.secret", store.session?.apiKey)
    }
}
