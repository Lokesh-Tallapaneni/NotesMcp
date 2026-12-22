package app.notesmcp.android.data.outbox

import android.content.Context
import androidx.room.Room
import androidx.room.withTransaction
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.core.time.IdGenerator
import app.notesmcp.android.data.local.AppDatabase
import app.notesmcp.android.data.local.ItemEntity
import app.notesmcp.android.data.local.OutboxState
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Connection
import app.notesmcp.android.data.remote.NotesApi
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.model.Priority
import app.notesmcp.android.domain.outbox.ActionState
import app.notesmcp.android.domain.outbox.ChangeKind
import app.notesmcp.android.domain.outbox.CheckOutcome
import app.notesmcp.android.domain.outbox.NewItem
import app.notesmcp.android.domain.outbox.Problem
import app.notesmcp.android.domain.outbox.QueuedChange
import app.notesmcp.android.domain.outbox.WaitReason
import java.time.Duration
import java.time.Instant
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import okhttp3.mockwebserver.SocketPolicy
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class OutboxTest {
    private lateinit var db: AppDatabase
    private lateinit var server: MockWebServer
    private lateinit var remembering: OutboxProcessor
    private lateinit var repository: DefaultOutboxRepository
    private lateinit var processor: OutboxProcessor
    private val handlers = mutableListOf<(RecordedRequest) -> MockResponse?>()
    private val requests = mutableListOf<RecordedRequest>()
    private val bodies = mutableListOf<String>()
    private var now = Instant.parse("2026-11-13T12:00:00Z")
    private var kicks = 0
    private var unauthorized = 0
    private var sent = 0
    private var canWrite = true
    private var nextId = 0

    private val json = ApiClient.defaultJson

    @Before
    fun setUp() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        db = Room.inMemoryDatabaseBuilder(context, AppDatabase::class.java).allowMainThreadQueries().build()
        server = MockWebServer().apply {
            dispatcher = object : Dispatcher() {
                override fun dispatch(request: RecordedRequest): MockResponse {
                    requests += request
                    bodies += request.body.clone().readUtf8()
                    handlers.firstNotNullOfOrNull { it(request) }?.let { return it }
                    return MockResponse().setResponseCode(404).setBody("{}")
                }
            }
            start()
        }
        val dispatchers = object : AppDispatchers {
            override val main: CoroutineDispatcher = Dispatchers.Unconfined
            override val io: CoroutineDispatcher = Dispatchers.IO
            override val default: CoroutineDispatcher = Dispatchers.Default
        }
        val connection = object : Connection {
            override fun baseUrl() = "http://127.0.0.1:${server.port}/"

            override fun apiKey() = "nmcp_test.key"
        }
        val api = NotesApi(ApiClient(OkHttpClient(), connection, dispatchers))
        val clock = AppClock { now }
        val ids = IdGenerator { "id${++nextId}" }
        repository = DefaultOutboxRepository(
            outbox = db.outboxDao(),
            items = db.itemDao(),
            transactor = object : Transactor {
                override suspend fun <T> run(block: suspend () -> T): T = db.withTransaction { block() }
            },
            env = OutboxEnvironment(clock, ids),
            api = api,
            canWrite = { canWrite },
            kick = OutboxKick { kicks++ }
        )
        processor = OutboxProcessor(api, db.outboxDao(), db.itemDao(), clock, json, { unauthorized++ }, { sent++ })
        remembering = OutboxProcessor(
            api,
            db.outboxDao(),
            db.itemDao(),
            clock,
            json,
            { unauthorized++ },
            { sent++ },
            staleAfter = { OutboxWindow.staleAfter(30) }
        )
    }

    @After
    fun tearDown() {
        server.shutdown()
        db.close()
    }

    private fun item(title: String, due: String? = null, priority: Priority? = null, project: String? = null) =
        NewItem(title, "", true, project, null, listOf("t"), due, priority)

    private fun ok(body: String) = MockResponse().setResponseCode(200).setBody(body)

    private fun itemJson(id: String, title: String = "x") =
        """{"id":"$id","title":"$title","created_at":"2026-11-13T12:00:00+00:00",""" +
            """"updated_at":"2026-11-13T12:00:00+00:00"}"""

    private fun on(path: String, method: String = "POST", response: (RecordedRequest) -> MockResponse) {
        handlers +=
            { request ->
                if (request.path?.substringBefore('?') == path &&
                    request.method == method
                ) {
                    response(request)
                } else {
                    null
                }
            }
    }

    private fun creates() = requests.indices.filter {
        requests[it].method == "POST" &&
            requests[it].path == "/api/v1/items"
    }

    private fun idempotencyKeyOf(index: Int) = Regex(
        "\"idempotency_key\":\"([^\"]+)\""
    ).find(bodies[index])!!.groupValues[1]

    private fun rows() = runBlocking { db.outboxDao().observeOpen().first() }

    private fun row(index: Int = 0) = rows()[index]

    // ---- writing before sending
    @Test
    fun aCreateIsWrittenWithItsKeyBeforeAnythingIsSent() = runBlocking {
        val ref = (repository.createItem(item("Buy milk")) as AppResult.Success).value
        assertEquals(0, requests.size)
        val saved = row()
        assertEquals(OutboxState.PENDING.name, saved.state)
        assertTrue(saved.idempotencyKey.isNotBlank())
        assertEquals(ref, saved.localRef)
        assertNotNull(db.itemDao().getItem(ref))
        assertTrue(db.itemDao().getItem(ref)!!.pending)
        assertEquals(1, kicks)
    }

    @Test
    fun theQueuedItemShowsUpWithItsTags() = runBlocking {
        val ref = (repository.createItem(item("Buy milk")) as AppResult.Success).value
        val pending = db.itemDao().observePending().first()
        assertEquals(listOf(ref), pending.map { it.item.id })
        assertEquals(listOf("t"), pending.first().tags.map { it.tagName })
        assertEquals("OPEN", pending.first().status?.status)
    }

    @Test
    fun aReadOnlyKeyCannotCreateAndNothingIsWritten() = runBlocking {
        canWrite = false
        val result = repository.createItem(item("x"))
        assertEquals(AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY), (result as AppResult.Failure).error)
        assertTrue(rows().isEmpty())
        assertEquals(0, kicks)
    }

    @Test
    fun aBlankTitleIsRefusedAtTheBoundary() = runBlocking {
        val result = repository.createItem(item("   "))
        assertTrue((result as AppResult.Failure).error is AppError.Validation)
        assertTrue(rows().isEmpty())
    }

    // ---- sending
    @Test
    fun aSuccessfulSendStoresTheServerIdAndReplacesThePendingRow() = runBlocking {
        val ref = (repository.createItem(item("Buy milk")) as AppResult.Success).value
        on("/api/v1/items") { ok(itemJson("SRV1", "Buy milk")) }
        val outcome = processor.processAll()
        assertTrue(outcome.finished)
        assertEquals(1, sent)
        assertNull(db.itemDao().getItem(ref))
        assertTrue(rows().isEmpty())
        assertTrue(bodies[0].contains("\"title\":\"Buy milk\""))
        assertTrue(bodies[0].contains("\"is_task\":true"))
    }

    @Test
    fun actionsAreSentInTheOrderTheyWereMade() = runBlocking {
        repository.createItem(item("first"))
        repository.createItem(item("second"))
        repository.createItem(item("third"))
        var n = 0
        on("/api/v1/items") { ok(itemJson("S${++n}")) }
        processor.processAll()
        assertEquals(
            listOf("first", "second", "third"),
            creates().map {
                Regex("\"title\":\"([^\"]+)\"").find(bodies[it])!!.groupValues[1]
            }
        )
    }

    @Test
    fun theSameKeyIsUsedOnEveryAttempt() = runBlocking {
        repository.createItem(item("Buy milk"))
        var calls = 0
        on("/api/v1/items") {
            if (++calls ==
                1
            ) {
                MockResponse().setResponseCode(503).setBody("down")
            } else {
                ok(itemJson("S1"))
            }
        }
        val first = processor.processAll()
        assertFalse(first.finished)
        now = now.plusSeconds(3600)
        processor.processAll()
        assertEquals(2, creates().size)
        assertEquals(idempotencyKeyOf(creates()[0]), idempotencyKeyOf(creates()[1]))
    }

    @Test
    fun aLostResponseIsRetriedWithTheSameKeySoTheServerCanDeduplicate() = runBlocking {
        repository.createItem(item("Buy milk"))
        var calls = 0
        on("/api/v1/items") {
            if (++calls ==
                1
            ) {
                MockResponse().setSocketPolicy(SocketPolicy.DISCONNECT_AFTER_REQUEST)
            } else {
                ok(itemJson("S1"))
            }
        }
        processor.processAll()
        assertNotNull(row().firstSentAt)
        assertEquals(OutboxState.PENDING.name, row().state)
        now = now.plusSeconds(3600)
        assertTrue(processor.processAll().finished)
        assertEquals(idempotencyKeyOf(creates()[0]), idempotencyKeyOf(creates()[1]))
    }

    @Test
    fun aCreateCarriesOnlyTheValuesTheUserSetAndQueuesNoFollowUps() = runBlocking {
        repository.createItem(item("a"))
        repository.createItem(item("b", due = "2026-11-20T17:00:00+00:00"))
        repository.createItem(item("c", priority = Priority.HIGH))
        assertTrue(rows().all { it.followUps == "[]" })
        assertFalse(rows()[0].payload.contains("2026") || rows()[0].payload.contains("high"))
        assertTrue(rows()[1].payload.contains("\"due\":\"2026-11-20T17:00:00+00:00\""))
        assertTrue(rows()[2].payload.contains("\"priority\":\"high\""))
    }

    @Test
    fun dueDateAndPriorityAreSentInTheCreateItself() = runBlocking {
        repository.createItem(item("a", due = "2026-11-20T17:00:00+00:00", priority = Priority.URGENT))
        on("/api/v1/items") { ok(itemJson("SRV1")) }
        assertTrue(processor.processAll().finished)
        assertEquals(listOf("POST /api/v1/items"), requests.map { "${it.method} ${it.path}" })
        assertTrue(bodies[0].contains("\"due\":\"2026-11-20T17:00:00+00:00\""))
        assertTrue(bodies[0].contains("\"priority\":\"urgent\""))
        assertFalse("a value the user did not set is not sent", bodies[0].contains("repeat"))
    }

    @Test
    fun aCreateQueuedByAnOlderBuildSendsItsFollowUpsAndRetriesOnlyThem() = runBlocking {
        repository.createItem(item("a"))
        val olderBuild = """[{"kind":"due","value":"2026-11-20T17:00:00+00:00"},{"kind":"priority","value":"low"}]"""
        db.outboxDao().update(row().copy(followUps = olderBuild))
        var patches = 0
        on("/api/v1/items") { ok(itemJson("SRV1")) }
        on("/api/v1/items/SRV1", "PATCH") {
            if (++patches ==
                1
            ) {
                MockResponse().setResponseCode(503).setBody("x")
            } else {
                ok(itemJson("SRV1"))
            }
        }
        processor.processAll()
        assertEquals("the server id is stored before the follow-up fails", "SRV1", row().serverId)
        now = now.plusSeconds(3600)
        assertTrue(processor.processAll().finished)
        assertEquals("the create is never repeated once it was answered", 1, creates().size)
        assertEquals("the due date is sent twice, then the priority", 3, requests.count { it.method == "PATCH" })
    }

    // ---- outcomes
    @Test
    fun aRejectedKeyPausesTheWholeQueueAndKeepsEverything() = runBlocking {
        repository.createItem(item("a"))
        repository.createItem(item("b"))
        on("/api/v1/items") {
            MockResponse().setResponseCode(401).setBody("""{"code":"invalid_api_key","message":"x"}""")
        }
        val outcome = processor.processAll()
        assertEquals(ProcessOutcome.Pause.UNAUTHORIZED, outcome.paused)
        assertEquals(1, unauthorized)
        assertEquals(1, creates().size)
        assertEquals(2, rows().size)
        assertTrue(rows().all { it.state == OutboxState.PENDING.name })
    }

    private fun firstCreateFailsWith(status: Int, body: String) {
        var calls = 0
        on("/api/v1/items") {
            if (++calls == 1) MockResponse().setResponseCode(status).setBody(body) else ok(itemJson("S$calls"))
        }
    }

    @Test
    fun aReadOnlyRefusalNeedsAttentionAndTheNextActionIsStillSent() = runBlocking {
        repository.createItem(item("a"))
        repository.createItem(item("b"))
        firstCreateFailsWith(409, """{"code":"read_only","message":"github items are read-only"}""")
        val outcome = processor.processAll()
        assertTrue(outcome.finished)
        assertEquals(2, creates().size)
        val action = repository.actions.first().single()
        assertEquals(ActionState.NEEDS_ATTENTION, action.state)
        assertEquals(Problem.ReadOnly, action.problem)
    }

    @Test
    fun aServerErrorThatStaysNeedsAttentionAndTheNextActionIsStillSent() = runBlocking {
        repository.createItem(item("a"))
        repository.createItem(item("b"))
        firstCreateFailsWith(500, """{"code":"internal","message":"boom"}""")
        assertTrue(processor.processAll().finished)
        assertEquals(2, creates().size)
        assertEquals(Problem.ServerFailed(500), repository.actions.first().single().problem)
    }

    @Test
    fun aServerThatIsBrieflyUnavailableHoldsTheLaterActionsInOrder() = runBlocking {
        repository.createItem(item("a"))
        repository.createItem(item("b"))
        firstCreateFailsWith(503, "down")
        val outcome = processor.processAll()
        assertFalse(outcome.finished)
        assertNotNull(outcome.retryAfterMs)
        assertEquals(1, creates().size)
        assertTrue(rows().all { it.state == OutboxState.PENDING.name })
    }

    @Test
    fun aKeyWithoutWriteScopeNeedsAttention() = runBlocking {
        repository.createItem(item("a"))
        on("/api/v1/items") {
            MockResponse().setResponseCode(
                403
            ).setBody("""{"code":"insufficient_scope","message":"m","details":{"needed":"write","actual":"read"}}""")
        }
        processor.processAll()
        val action = repository.actions.first().single()
        assertEquals(ActionState.NEEDS_ATTENTION, action.state)
        assertEquals(Problem.Scope("write"), action.problem)
    }

    @Test
    fun aRuleHoldNeedsAttentionWithTheServerMessage() = runBlocking {
        repository.createItem(item("a"))
        on("/api/v1/items") {
            MockResponse().setResponseCode(403).setBody("""{"code":"held_by_rule","message":"held by your rule"}""")
        }
        processor.processAll()
        assertEquals(Problem.Refused("held by your rule"), repository.actions.first().single().problem)
    }

    @Test
    fun aValidationErrorKeepsTheFieldAndReason() = runBlocking {
        repository.createItem(item("a"))
        on("/api/v1/items") {
            MockResponse().setResponseCode(
                422
            ).setBody("""{"code":"validation","message":"m","details":{"field":"title","reason":"too long"}}""")
        }
        processor.processAll()
        assertEquals(Problem.Invalid("title", "too long"), repository.actions.first().single().problem)
    }

    @Test
    fun aDeletedProjectNeedsAttentionAndCanBeCreatedWithoutIt() = runBlocking {
        repository.createItem(item("a", project = "GONE"))
        var calls = 0
        on("/api/v1/items") {
            if (++calls ==
                1
            ) {
                MockResponse().setResponseCode(
                    404
                ).setBody("""{"code":"not_found","message":"project not found: GONE"}""")
            } else {
                ok(itemJson("S1"))
            }
        }
        processor.processAll()
        val action = repository.actions.first().single()
        assertEquals(Problem.ProjectGone, action.problem)
        repository.createWithoutProject(action.id)
        assertTrue(processor.processAll().finished)
        assertFalse(bodies.last().contains("project_id\":\"GONE"))
    }

    @Test
    fun aConflictNeedsAttentionAndIsNeverRetriedOnItsOwn() = runBlocking {
        repository.createItem(item("a"))
        on("/api/v1/items") {
            MockResponse().setResponseCode(409).setBody("""{"code":"conflict","message":"different"}""")
        }
        processor.processAll()
        processor.processAll()
        assertEquals(1, creates().size)
        assertEquals(Problem.Conflict("different"), repository.actions.first().single().problem)
    }

    @Test
    fun aRateLimitWaitsForRetryAfterAndStopsTheRun() = runBlocking {
        repository.createItem(item("a"))
        repository.createItem(item("b"))
        on("/api/v1/items") {
            MockResponse().setResponseCode(429).setBody("Too Many Requests").addHeader("Retry-After", "21")
        }
        val outcome = processor.processAll()
        assertEquals(21_000L, outcome.retryAfterMs)
        assertEquals(1, creates().size)
        assertEquals(OutboxState.PENDING.name, row().state)
        assertEquals(now.toEpochMilli() + 21_000L, row().nextAttemptAt)
    }

    @Test
    fun aMissingRoutePausesTheQueueBecauseTheServerIsTooOld() = runBlocking {
        repository.createItem(item("a"))
        on("/api/v1/items") { MockResponse().setResponseCode(404).setBody("""{"detail":"Not Found"}""") }
        assertEquals(ProcessOutcome.Pause.SERVER_TOO_OLD, processor.processAll().paused)
        assertEquals(OutboxState.PENDING.name, row().state)
    }

    @Test
    fun noConnectionKeepsEverythingAndBacksOff() = runBlocking {
        repository.createItem(item("a"))
        server.shutdown()
        val outcome = processor.processAll()
        assertFalse(outcome.finished)
        assertNotNull(outcome.retryAfterMs)
        assertEquals(OutboxState.PENDING.name, row().state)
        assertTrue(row().nextAttemptAt!! > now.toEpochMilli())
    }

    @Test
    fun anActionIsNotSentBeforeItsRetryTime() = runBlocking {
        repository.createItem(item("a"))
        on("/api/v1/items") { MockResponse().setResponseCode(503).setBody("x") }
        processor.processAll()
        val before = requests.size
        processor.processAll()
        assertEquals(before, requests.size)
    }

    @Test
    fun aLaterActionWaitsBehindAnEarlierOneThatIsWaitingToRetry() = runBlocking {
        repository.createItem(item("first"))
        repository.createItem(item("second"))
        db.outboxDao().update(rows()[0].copy(nextAttemptAt = now.plusSeconds(60).toEpochMilli()))
        on("/api/v1/items") { ok(itemJson("S1")) }
        val outcome = processor.processAll()
        assertTrue("nothing is sent while the first is waiting", creates().isEmpty())
        assertFalse(outcome.finished)
        assertTrue((outcome.retryAfterMs ?: 0L) in 1L..60_000L)
    }

    @Test
    fun onceTheRetryTimeHasPassedBothAreSentInOrder() = runBlocking {
        repository.createItem(item("first"))
        repository.createItem(item("second"))
        db.outboxDao().update(rows()[0].copy(nextAttemptAt = now.plusSeconds(60).toEpochMilli()))
        on("/api/v1/items") { ok(itemJson("S1")) }
        processor.processAll()
        now = now.plusSeconds(61)
        assertTrue(processor.processAll().finished)
        val titles = creates().map { bodies[it] }
        assertEquals(2, titles.size)
        assertTrue(titles[0].contains("first") && titles[1].contains("second"))
    }

    @Test
    fun anActionThatNeedsAttentionDoesNotHoldLaterOnesBack() = runBlocking {
        repository.createItem(item("stuck"))
        repository.createItem(item("fine"))
        db.outboxDao().update(rows()[0].copy(state = OutboxState.NEEDS_ATTENTION.name))
        on("/api/v1/items") { ok(itemJson("S2")) }
        processor.processAll()
        assertEquals(1, creates().size)
    }

    // ---- never lost, never duplicated
    @Test
    fun aKilledSendIsPickedUpAgainWithTheSameKey() = runBlocking {
        repository.createItem(item("a"))
        val first = row()
        db.outboxDao().update(first.copy(state = OutboxState.SENDING.name, firstSentAt = now.toEpochMilli()))
        db.outboxDao().resetSending()
        on("/api/v1/items") { ok(itemJson("S1")) }
        assertTrue(processor.processAll().finished)
        assertEquals(first.idempotencyKey, idempotencyKeyOf(creates().single()))
    }

    @Test
    fun anOldSentActionIsNeverSentAgainOnItsOwn() = runBlocking {
        repository.createItem(item("a"))
        val queued = row()
        db.outboxDao().update(queued.copy(firstSentAt = now.minus(Duration.ofHours(21)).toEpochMilli()))
        processor.processAll()
        assertEquals(0, requests.size)
        assertEquals(Problem.MaybeExists, repository.actions.first().single().problem)
    }

    @Test
    fun aServerThatRemembersKeysGetsAnOldCreateResentWithTheSameKey() = runBlocking {
        repository.createItem(item("a"))
        val queued = row()
        db.outboxDao().update(queued.copy(firstSentAt = now.minus(Duration.ofHours(30)).toEpochMilli()))
        on("/api/v1/items") { ok(itemJson("S1")) }
        assertTrue(remembering.processAll().finished)
        assertEquals(queued.idempotencyKey, idempotencyKeyOf(creates().single()))
        assertTrue(rows().isEmpty())
    }

    @Test
    fun evenARememberingServerIsNotTrustedPastItsWindow() = runBlocking {
        repository.createItem(item("a"))
        val queued = row()
        db.outboxDao().update(queued.copy(firstSentAt = now.minus(Duration.ofDays(40)).toEpochMilli()))
        remembering.processAll()
        assertEquals(0, requests.size)
        assertEquals(Problem.MaybeExists, repository.actions.first().single().problem)
    }

    @Test
    fun aRecentlySentActionIsStillRetriedAutomatically() = runBlocking {
        repository.createItem(item("a"))
        val queued = row()
        db.outboxDao().update(queued.copy(firstSentAt = now.minus(Duration.ofHours(19)).toEpochMilli()))
        on("/api/v1/items") { ok(itemJson("S1")) }
        assertTrue(processor.processAll().finished)
    }

    @Test
    fun sendAnywayUsesANewKeyAndSendsAgain() = runBlocking {
        repository.createItem(item("a"))
        val queued = row()
        db.outboxDao().update(queued.copy(firstSentAt = now.minus(Duration.ofHours(30)).toEpochMilli()))
        processor.processAll()
        repository.sendAnyway(repository.actions.first().single().id)
        on("/api/v1/items") { ok(itemJson("S1")) }
        assertTrue(processor.processAll().finished)
        assertNotEquals(queued.idempotencyKey, idempotencyKeyOf(creates().single()))
    }

    @Test
    fun checkFindsAnItemThatAlreadyReachedTheServer() = runBlocking {
        repository.createItem(item("Buy milk"))
        val queued = row()
        db.outboxDao().update(queued.copy(firstSentAt = now.minus(Duration.ofHours(30)).toEpochMilli()))
        processor.processAll()
        on("/api/v1/queries/find-items", "GET") {
            ok("""{"items":[${itemJson("FOUND", "Buy milk")}],"truncated":false}""")
        }
        val id = repository.actions.first().single().id
        assertEquals(CheckOutcome.FOUND_ON_SERVER, (repository.check(id) as AppResult.Success).value)
        assertTrue(rows().isEmpty())
        assertTrue(requests.last().path!!.contains("created_after="))
    }

    @Test
    fun checkSaysSoWhenNothingMatches() = runBlocking {
        repository.createItem(item("Buy milk"))
        val queued = row()
        db.outboxDao().update(queued.copy(firstSentAt = now.minus(Duration.ofHours(30)).toEpochMilli()))
        on("/api/v1/queries/find-items", "GET") { ok("""{"items":[],"truncated":false}""") }
        val id = repository.actions.first().single().id
        assertEquals(CheckOutcome.NOT_FOUND, (repository.check(id) as AppResult.Success).value)
        assertEquals(1, rows().size)
    }

    @Test
    fun checkOnAnItemFoundOnTheServerFinishesItBecauseTheCreateCarriedEverything() = runBlocking {
        repository.createItem(item("Buy milk", due = "2026-11-20T17:00:00+00:00", priority = Priority.HIGH))
        val queued = row()
        db.outboxDao().update(queued.copy(firstSentAt = now.minus(Duration.ofHours(30)).toEpochMilli()))
        processor.processAll()
        on("/api/v1/queries/find-items", "GET") {
            ok("""{"items":[${itemJson("FOUND", "Buy milk")}],"truncated":false}""")
        }
        val id = repository.actions.first().single().id
        assertEquals(CheckOutcome.FOUND_ON_SERVER, (repository.check(id) as AppResult.Success).value)
        val after = row()
        assertEquals("FOUND", after.serverId)
        assertEquals("nothing is left to send", OutboxState.DONE.name, after.state)
    }

    @Test
    fun checkWorksOnAQueuedProjectAndFindsItByName() = runBlocking {
        repository.createProject("Launch")
        val queued = row()
        db.outboxDao().update(queued.copy(firstSentAt = now.minus(Duration.ofHours(30)).toEpochMilli()))
        on("/api/v1/projects", "GET") {
            ok("""{"items":[{"id":"PROJ1","name":"launch","created_at":"x","updated_at":"x"}],"total":1}""")
        }
        val id = repository.actions.first().single().id
        assertEquals(CheckOutcome.FOUND_ON_SERVER, (repository.check(id) as AppResult.Success).value)
        assertTrue(rows().isEmpty())
    }

    @Test
    fun checkOnAQueuedProjectThatIsNotThereSaysSo() = runBlocking {
        repository.createProject("Launch")
        val queued = row()
        db.outboxDao().update(queued.copy(firstSentAt = now.minus(Duration.ofHours(30)).toEpochMilli()))
        on("/api/v1/projects", "GET") { ok("""{"items":[],"total":0}""") }
        val id = repository.actions.first().single().id
        assertEquals(CheckOutcome.NOT_FOUND, (repository.check(id) as AppResult.Success).value)
        assertEquals(1, rows().size)
    }

    @Test
    fun checkWorksOnAQueuedTagIgnoringCaseAndSpaces() = runBlocking {
        repository.createTag("Work Stuff")
        val queued = row()
        db.outboxDao().update(queued.copy(firstSentAt = now.minus(Duration.ofHours(30)).toEpochMilli()))
        on("/api/v1/tags", "GET") { ok("""{"items":[{"name":"work-stuff","item_count":2}],"total":1}""") }
        val id = repository.actions.first().single().id
        assertEquals(CheckOutcome.FOUND_ON_SERVER, (repository.check(id) as AppResult.Success).value)
        assertTrue(rows().isEmpty())
    }

    // ---- projects and tags
    @Test
    fun aTaskQueuedUnderAQueuedProjectGetsTheRealProjectId() = runBlocking {
        val project = (repository.createProject("Launch") as AppResult.Success).value
        repository.createItem(item("task", project = project))
        on("/api/v1/projects") { ok("""{"id":"PROJ1","name":"Launch","created_at":"x","updated_at":"x"}""") }
        on("/api/v1/items") { ok(itemJson("S1")) }
        assertTrue(processor.processAll().finished)
        assertTrue(bodies.last().contains("\"project_id\":\"PROJ1\""))
        assertFalse(bodies.last().contains("local:"))
    }

    @Test
    fun aTaskWaitsWhileItsProjectIsStuck() = runBlocking {
        val project = (repository.createProject("Launch") as AppResult.Success).value
        repository.createItem(item("task", project = project))
        on("/api/v1/projects") {
            MockResponse().setResponseCode(
                422
            ).setBody("""{"code":"validation","message":"m","details":{"field":"name","reason":"bad"}}""")
        }
        on("/api/v1/items") { ok(itemJson("S1")) }
        processor.processAll()
        assertEquals(0, creates().size)
        assertEquals(OutboxState.PENDING.name, rows()[1].state)
    }

    @Test
    fun discardingAProjectLetsItsTasksGoWithoutOne() = runBlocking {
        val project = (repository.createProject("Launch") as AppResult.Success).value
        repository.createItem(item("task", project = project))
        repository.discard(rows()[0].id)
        on("/api/v1/items") { ok(itemJson("S1")) }
        assertTrue(processor.processAll().finished)
        assertFalse(bodies.single().contains("project_id"))
    }

    @Test
    fun aProjectThatWasSentBeforeIsLookedUpByNameInsteadOfCreatedTwice() = runBlocking {
        repository.createProject("Launch")
        db.outboxDao().update(row().copy(firstSentAt = now.toEpochMilli() - 1000))
        on("/api/v1/projects", "GET") {
            ok("""{"items":[{"id":"P9","name":"Launch","created_at":"x","updated_at":"x"}],"total":1}""")
        }
        on("/api/v1/projects") { ok("""{"id":"DUP","name":"Launch","created_at":"x","updated_at":"x"}""") }
        assertTrue(processor.processAll().finished)
        assertEquals(0, requests.count { it.method == "POST" && it.path == "/api/v1/projects" })
    }

    @Test
    fun aTagThatAlreadyExistsCountsAsSuccess() = runBlocking {
        repository.createTag("errand")
        on("/api/v1/tags") { ok("""{"id":"T1","name":"errand","item_count":0}""") }
        assertTrue(processor.processAll().finished)
        assertTrue(rows().isEmpty())
    }

    // ---- editing and discarding pending items
    @Test
    fun aPendingItemCanBeRenamedBeforeItIsSent() = runBlocking {
        val ref = (repository.createItem(item("Old")) as AppResult.Success).value
        assertTrue(repository.renamePending(ref, "New") is AppResult.Success)
        on("/api/v1/items") { ok(itemJson("S1")) }
        processor.processAll()
        assertTrue(bodies.single().contains("\"title\":\"New\""))
    }

    @Test
    fun aPendingItemCannotBeRenamedOnceARequestLeft() = runBlocking {
        val ref = (repository.createItem(item("Old")) as AppResult.Success).value
        db.outboxDao().update(row().copy(firstSentAt = now.toEpochMilli()))
        val result = repository.renamePending(ref, "New")
        assertEquals(AppError.NotAllowed(AppError.NotAllowed.Reason.PENDING_ITEM), (result as AppResult.Failure).error)
    }

    @Test
    fun discardingAPendingItemRemovesBothTheQueueRowAndTheItem() = runBlocking {
        val ref = (repository.createItem(item("x")) as AppResult.Success).value
        repository.discard(row().id)
        assertTrue(rows().isEmpty())
        assertNull(db.itemDao().getItem(ref))
        assertTrue(db.itemDao().observePending().first().isEmpty())
    }

    @Test
    fun aRefreshNeverTouchesAPendingItem() = runBlocking {
        val ref = (repository.createItem(item("mine")) as AppResult.Success).value
        db.itemDao().replaceScopes(mapOf("tasks.all" to emptyList()))
        assertNotNull(db.itemDao().getItem(ref))
    }

    @Test
    fun retryClearsTheProblemAndSendsAgain() = runBlocking {
        repository.createItem(item("a"))
        var calls = 0
        on("/api/v1/items") {
            if (++calls ==
                1
            ) {
                MockResponse().setResponseCode(403).setBody("""{"code":"held_by_rule","message":"m"}""")
            } else {
                ok(itemJson("S1"))
            }
        }
        processor.processAll()
        repository.retry(repository.actions.first().single().id)
        assertTrue(processor.processAll().finished)
        assertEquals(2, creates().size)
    }

    // --- A10: changes to existing items wait in the outbox while offline -------------------------------------------

    private fun savedItem(id: String, done: Boolean = false, due: String? = null) = runBlocking {
        db.itemDao().insertPending(
            ItemEntity(
                id = id, title = "Item $id", isTask = true, done = done, dueAt = due, projectName = null,
                source = "local", priority = null, updatedAt = "2026-11-13T12:00:00+00:00", pending = false,
                syncedAt = 0L
            )
        )
    }

    private fun changes() = runBlocking { repository.actions.first().mapNotNull { it.change } }

    @Test
    fun a_queued_completion_shows_done_at_once_and_is_one_open_action() = runBlocking {
        savedItem("t1")
        assertEquals(AppResult.Success(Unit), repository.queueChange("t1", ItemAction.Complete()))
        assertTrue(db.itemDao().getItem("t1")!!.done)
        assertEquals(listOf(QueuedChange("t1", ChangeKind.COMPLETE, null)), changes())
        assertEquals(1, kicks)
        assertEquals(0, requests.size)
    }

    @Test
    fun a_later_change_of_the_same_kind_replaces_the_unsent_one_and_keeps_the_original_state() = runBlocking {
        savedItem("t1")
        repository.queueChange("t1", ItemAction.Complete())
        repository.queueChange("t1", ItemAction.Reopen)
        assertEquals(listOf(QueuedChange("t1", ChangeKind.REOPEN, null)), changes())
        assertFalse(db.itemDao().getItem("t1")!!.done)
        // throwing the replacement away puts back what the list showed before the first change
        repository.discard(repository.actions.first().single().id)
        assertFalse(db.itemDao().getItem("t1")!!.done)
        assertTrue(changes().isEmpty())
    }

    @Test
    fun different_kinds_for_one_item_wait_side_by_side_in_order() = runBlocking {
        savedItem("t1")
        repository.queueChange("t1", ItemAction.SetDue("2026-11-21T09:00:00+00:00"))
        repository.queueChange("t1", ItemAction.Snooze("2026-11-22T09:00:00+00:00"))
        repository.queueChange("t1", ItemAction.Complete())
        assertEquals(
            listOf(ChangeKind.SET_DUE, ChangeKind.SNOOZE, ChangeKind.COMPLETE),
            changes().map { it.kind }
        )
    }

    @Test
    fun throwing_a_queued_completion_away_restores_the_list() = runBlocking {
        savedItem("t1", done = false, due = "2026-11-15T09:00:00+00:00")
        repository.queueChange("t1", ItemAction.Complete())
        repository.queueChange("t1", ItemAction.ClearDue)
        repository.actions.first().forEach { repository.discard(it.id) }
        val back = db.itemDao().getItem("t1")!!
        assertFalse(back.done)
        assertEquals("2026-11-15T09:00:00+00:00", back.dueAt)
    }

    @Test
    fun a_key_that_cannot_write_queues_nothing_and_an_unsent_item_is_refused() = runBlocking {
        savedItem("t1")
        canWrite = false
        assertEquals(
            AppResult.Failure(AppError.NotAllowed(AppError.NotAllowed.Reason.READ_ONLY_KEY)),
            repository.queueChange("t1", ItemAction.Complete())
        )
        canWrite = true
        assertEquals(
            AppResult.Failure(AppError.NotAllowed(AppError.NotAllowed.Reason.PENDING_ITEM)),
            repository.queueChange("local:abc", ItemAction.Complete())
        )
        assertEquals(
            AppResult.Failure(AppError.Validation(null, "cannot be queued")),
            repository.queueChange("t1", ItemAction.Archive)
        )
        assertTrue(changes().isEmpty())
    }

    @Test
    fun the_processor_sends_each_queued_change_in_order_and_marks_them_done() = runBlocking {
        savedItem("t1")
        on("/api/v1/items/t1/due") { ok("{}") }
        on("/api/v1/items/t1", method = "PATCH") { ok(itemJson("t1")) }
        repository.queueChange("t1", ItemAction.SetDue("2026-11-21T09:00:00+00:00"))
        repository.queueChange("t1", ItemAction.Snooze("2026-11-22T09:00:00+00:00"))
        repository.queueChange("t1", ItemAction.Complete())
        val outcome = processor.processAll()
        assertTrue(outcome.finished)
        assertEquals(
            listOf("PATCH /api/v1/items/t1", "PATCH /api/v1/items/t1", "PATCH /api/v1/items/t1"),
            requests.map { "${it.method} ${it.path}" }
        )
        // Three sends, one refresh of the lists after the run.
        assertEquals(1, sent)
        assertTrue(repository.actions.first().isEmpty())
    }

    @Test
    fun each_queued_change_carries_the_version_it_was_made_on_and_the_next_follows_the_answer() = runBlocking {
        savedItem("t1")
        var version = 0
        on("/api/v1/items/t1", method = "PATCH") {
            version++
            ok("""{"id":"t1","title":"x","created_at":"2026-11-13T12:00:00+00:00","updated_at":"v$version"}""")
        }
        repository.queueChange("t1", ItemAction.SetDue("2026-11-21T09:00:00+00:00"))
        repository.queueChange("t1", ItemAction.Complete())
        assertTrue(processor.processAll().finished)
        val sentVersions = bodies.map {
            json.parseToJsonElement(it).jsonObject["expected_updated_at"]?.jsonPrimitive?.content
        }
        // The phone's own first change moves the second to the version it left, so it is not refused.
        assertEquals(listOf("2026-11-13T12:00:00+00:00", "v1"), sentVersions)
        assertEquals("v2", db.itemDao().getItem("t1")!!.updatedAt)
    }

    @Test
    fun a_change_refused_as_changed_elsewhere_waits_for_the_person_and_apply_anyway_sends_it_over() = runBlocking {
        savedItem("t1")
        var stale = true
        on("/api/v1/items/t1", method = "PATCH") {
            if (stale) {
                MockResponse().setResponseCode(409).setBody("""{"code":"stale_write","message":"changed"}""")
            } else {
                ok(itemJson("t1"))
            }
        }
        repository.queueChange("t1", ItemAction.SetDue("2026-11-21T09:00:00+00:00"))
        processor.processAll()
        val held = repository.actions.first().single()
        assertEquals(Problem.ChangedElsewhere, held.problem)
        stale = false
        repository.applyAnyway(held.id)
        assertTrue(processor.processAll().finished)
        assertFalse("expected_updated_at" in json.parseToJsonElement(bodies.last()).jsonObject)
        assertTrue(repository.actions.first().isEmpty())
    }

    @Test
    fun a_change_the_server_cannot_reach_waits_and_is_sent_again_with_nothing_lost() = runBlocking {
        savedItem("t1")
        on("/api/v1/items/t1", method = "PATCH") { MockResponse().setResponseCode(503).setBody("{}") }
        repository.queueChange("t1", ItemAction.Complete())
        val first = processor.processAll()
        assertFalse(first.finished)
        assertEquals(1, repository.actions.first().size)
        handlers.clear()
        on("/api/v1/items/t1", method = "PATCH") { ok("{}") }
        now = now.plus(Duration.ofMinutes(20))
        assertTrue(processor.processAll().finished)
        assertTrue(repository.actions.first().isEmpty())
    }

    @Test
    fun an_item_that_is_gone_stops_the_change_for_the_user_and_does_not_hold_the_rest() = runBlocking {
        savedItem("t1")
        savedItem("t2")
        on("/api/v1/items/t1", method = "PATCH") {
            MockResponse().setResponseCode(404).setBody("""{"code":"not_found"}""")
        }
        on("/api/v1/items/t2", method = "PATCH") { ok("{}") }
        repository.queueChange("t1", ItemAction.Complete())
        repository.queueChange("t2", ItemAction.Complete())
        processor.processAll()
        val left = repository.actions.first()
        assertEquals(1, left.size)
        assertEquals(ActionState.NEEDS_ATTENTION, left.single().state)
        assertEquals(Problem.NotFound, left.single().problem)
        assertEquals("t1", left.single().change!!.itemId)
    }

    @Test
    fun a_change_sent_long_ago_is_still_sent_again_because_it_only_sets_a_state() = runBlocking {
        savedItem("t1")
        on("/api/v1/items/t1", method = "PATCH") { MockResponse().setResponseCode(503).setBody("{}") }
        repository.queueChange("t1", ItemAction.Complete())
        remembering.processAll()
        handlers.clear()
        on("/api/v1/items/t1", method = "PATCH") { ok("{}") }
        now = now.plus(Duration.ofHours(48))
        remembering.processAll()
        assertTrue(repository.actions.first().isEmpty())
    }

    @Test
    fun a_completion_that_waits_on_other_items_stops_for_the_user_and_never_holds_the_queue() = runBlocking {
        savedItem("t1")
        savedItem("t2")
        on("/api/v1/items/t1", method = "PATCH") {
            if (it.body.clone().readUtf8().contains("\"force\":true")) {
                ok("{}")
            } else {
                MockResponse().setResponseCode(409)
                    .setBody(
                        """{"code":"blocked_by_dependencies","message":"blocked","details":{"blocker_ids":["a","b"]}}"""
                    )
            }
        }
        on("/api/v1/items/t2", method = "PATCH") { ok("{}") }
        repository.queueChange("t1", ItemAction.Complete())
        repository.queueChange("t2", ItemAction.Complete())
        assertTrue(processor.processAll().finished)
        val stuck = repository.actions.first().single()
        assertEquals(Problem.Blocked(2), stuck.problem)
        assertEquals("t1", stuck.change!!.itemId)
        repository.completeAnyway(stuck.id)
        assertTrue(processor.processAll().finished)
        assertTrue(repository.actions.first().isEmpty())
        assertTrue(bodies.last().contains("\"force\":true"))
    }

    @Test
    fun a_server_answer_that_sending_again_cannot_change_does_not_hold_the_later_actions() = runBlocking {
        savedItem("t1")
        savedItem("t2")
        on("/api/v1/items/t1", method = "PATCH") { MockResponse().setResponseCode(405).setBody("{}") }
        on("/api/v1/items/t2", method = "PATCH") { ok("{}") }
        repository.queueChange("t1", ItemAction.Complete())
        repository.queueChange("t2", ItemAction.Complete())
        assertTrue(processor.processAll().finished)
        assertEquals(Problem.Unexpected("HTTP 405"), repository.actions.first().single().problem)
    }

    @Test
    fun a_change_waiting_to_be_tried_again_says_why() = runBlocking {
        savedItem("t1")
        on("/api/v1/items/t1", method = "PATCH") { MockResponse().setResponseCode(503).setBody("{}") }
        repository.queueChange("t1", ItemAction.Complete())
        processor.processAll()
        val waiting = repository.actions.first().single()
        assertEquals(ActionState.PENDING, waiting.state)
        assertNull(waiting.problem)
        assertEquals(WaitReason.SERVER_UNAVAILABLE, waiting.waiting)
    }
}
