package app.notesmcp.android.ui.feature.map

import app.notesmcp.android.core.dispatchers.AppDispatchers
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.core.time.SystemAppClock
import app.notesmcp.android.data.remote.ApiClient
import app.notesmcp.android.data.remote.Connection
import app.notesmcp.android.data.remote.TreeApi
import app.notesmcp.android.data.repository.TreeRepository
import app.notesmcp.android.domain.freshness.Freshness
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class TreeViewModelTest {
    private lateinit var server: MockWebServer
    private val answers = mutableMapOf<String, MockResponse>()

    private val dispatchers = object : AppDispatchers {
        override val main: CoroutineDispatcher = Dispatchers.Unconfined
        override val io: CoroutineDispatcher = Dispatchers.Unconfined
        override val default: CoroutineDispatcher = Dispatchers.Unconfined
    }

    @Before
    fun setUp() {
        Dispatchers.setMain(UnconfinedTestDispatcher())
        server = MockWebServer().apply {
            dispatcher = object : Dispatcher() {
                override fun dispatch(request: RecordedRequest): MockResponse =
                    answers[request.path] ?: MockResponse().setResponseCode(404)
            }
            start()
        }
    }

    @After
    fun tearDown() {
        server.shutdown()
        Dispatchers.resetMain()
    }

    private fun viewModel(clock: AppClock = SystemAppClock): TreeViewModel {
        val connection = object : Connection {
            override fun baseUrl(): String? = server.url("/").toString()

            override fun apiKey(): String? = "nmcp_abc.secret"
        }
        return TreeViewModel(TreeRepository(TreeApi(ApiClient(OkHttpClient(), connection, dispatchers))), clock)
    }

    private fun page(ids: List<String>, total: Int, next: String?, loose: Int? = null): MockResponse {
        val cursor = next?.let { "\"$it\"" } ?: "null"
        val rows = ids.joinToString(",") {
            """{"id":"$it","title":"$it","status":"open","source":"local","children":2,"total_below":2}"""
        }
        return MockResponse().setBody(
            """{"total":$total,"next_cursor":$cursor,"loose_total":${loose ?: "null"},"items":[$rows]}"""
        )
    }

    private fun awaitPaged(vm: TreeViewModel): TreeUiState.Paged {
        repeat(200) {
            (vm.state.value as? TreeUiState.Paged)?.takeIf { it.loading.isEmpty() }?.let { return it }
            Thread.sleep(10)
        }
        error("no page: ${vm.state.value}")
    }

    @Test
    fun theTreeSaysHowOldItIsForTheFooterItsRefreshLivesIn() {
        answers["/api/ui/tree?limit=200"] = page(listOf("a"), total = 1, next = null)
        assertEquals(Freshness.JustNow, awaitPaged(viewModel()).freshness)
    }

    @Test
    fun rootsComeFirstAndOpenOnDemandWithMoreAndNoParent() {
        answers["/api/ui/tree?limit=200"] = page(listOf("a", "b"), total = 3, next = "c2", loose = 5)
        answers["/api/ui/tree?parent_id=a&limit=200"] = page(listOf("a1"), total = 1, next = null)
        answers["/api/ui/tree?cursor=c2&limit=200"] = page(listOf("c"), total = 3, next = null)
        val vm = viewModel()
        val first = awaitPaged(vm).lines
        assertEquals(4, first.size)
        assertEquals(TreeLine.More(null, 0, 1), first[2])
        assertEquals(TreeLine.Loose(5, expanded = false), first[3])
        vm.toggle("a")
        val opened = awaitPaged(vm).lines.filterIsInstance<TreeLine.Node>()
        assertEquals(listOf("a" to 0, "a1" to 1, "b" to 0), opened.map { it.node.id to it.depth })
        vm.more("<root>")
        val all = awaitPaged(vm).lines
        assertTrue(all.none { it is TreeLine.More })
        assertEquals(listOf("a", "a1", "b", "c"), all.filterIsInstance<TreeLine.Node>().map { it.node.id })
    }

    @Test
    fun anOlderServerShowsTheSavedWholeTree() {
        val vm = viewModel()
        repeat(200) {
            if (vm.state.value == TreeUiState.Fallback) return
            Thread.sleep(10)
        }
        error("expected the fallback, got ${vm.state.value}")
    }

    @Test
    fun aServerErrorOnTheFirstLevelIsShownAndCanBeRetried() {
        answers["/api/ui/tree?limit=200"] = MockResponse().setResponseCode(500).setBody("{\"error\":\"boom\"}")
        val vm = viewModel()
        repeat(200) {
            if (vm.state.value !is TreeUiState.Failed) Thread.sleep(10)
        }
        assertTrue("got ${vm.state.value}", vm.state.value is TreeUiState.Failed)
        answers["/api/ui/tree?limit=200"] = page(listOf("a"), total = 1, next = null)
        vm.retry()
        assertEquals(listOf("a"), awaitPaged(vm).lines.filterIsInstance<TreeLine.Node>().map { it.node.id })
    }

    private fun awaitRefreshed(vm: TreeViewModel) {
        repeat(200) {
            if (!vm.refreshing.value) return
            Thread.sleep(10)
        }
        error("still refreshing")
    }

    @Test
    fun refreshReadsTheRootAndEveryOpenLevelAgainAndKeepsWhatIsOpen() {
        answers["/api/ui/tree?limit=200"] = page(listOf("a", "b"), total = 2, next = null)
        answers["/api/ui/tree?parent_id=a&limit=200"] = page(listOf("a1"), total = 1, next = null)
        val vm = viewModel()
        awaitPaged(vm)
        vm.toggle("a")
        awaitPaged(vm)
        answers["/api/ui/tree?limit=200"] = page(listOf("a", "b", "z"), total = 3, next = null)
        answers["/api/ui/tree?parent_id=a&limit=200"] = page(listOf("a1", "a2"), total = 2, next = null)
        vm.refresh()
        awaitRefreshed(vm)
        val nodes = awaitPaged(vm).lines.filterIsInstance<TreeLine.Node>()
        assertEquals(listOf("a" to 0, "a1" to 1, "a2" to 1, "b" to 0, "z" to 0), nodes.map { it.node.id to it.depth })
        assertTrue("a stays open", nodes.first { it.node.id == "a" }.expanded)
    }

    @Test
    fun aRefreshThatFailsKeepsTheTreeOnScreenAndShowsTheError() {
        answers["/api/ui/tree?limit=200"] = page(listOf("a", "b"), total = 2, next = null)
        val vm = viewModel()
        awaitPaged(vm)
        answers["/api/ui/tree?limit=200"] = MockResponse().setResponseCode(500).setBody("{\"error\":\"boom\"}")
        vm.refresh()
        awaitRefreshed(vm)
        val after = awaitPaged(vm)
        assertEquals(listOf("a", "b"), after.lines.filterIsInstance<TreeLine.Node>().map { it.node.id })
        assertTrue("the error is shown", after.error != null)
        answers["/api/ui/tree?limit=200"] = page(listOf("a", "b", "c"), total = 3, next = null)
        vm.refresh()
        awaitRefreshed(vm)
        val healed = awaitPaged(vm)
        assertEquals(listOf("a", "b", "c"), healed.lines.filterIsInstance<TreeLine.Node>().map { it.node.id })
        assertEquals(null, healed.error)
    }

    @Test
    fun comingBackReadsTheTreeAgainOnlyWhenTheLastReadIsOld() {
        answers["/api/ui/tree?limit=200"] = page(listOf("a"), total = 1, next = null)
        var now = java.time.Instant.parse("2026-11-28T10:00:00Z")
        val vm = viewModel { now }
        awaitPaged(vm)
        val before = server.requestCount
        answers["/api/ui/tree?limit=200"] = page(listOf("a", "b"), total = 2, next = null)
        now = now.plusSeconds(10)
        vm.refreshIfStale()
        assertEquals("a young read is left alone", before, server.requestCount)
        now = now.plusSeconds(25)
        vm.refreshIfStale()
        awaitRefreshed(vm)
        assertEquals(listOf("a", "b"), awaitPaged(vm).lines.filterIsInstance<TreeLine.Node>().map { it.node.id })
    }

    @Test
    fun aNestedLineIsKeyedByItsPathFromTheTop() {
        answers["/api/ui/tree?limit=200"] = page(listOf("a", "b"), total = 2, next = null)
        answers["/api/ui/tree?parent_id=a&limit=200"] = page(listOf("a1"), total = 1, next = null)
        val vm = viewModel()
        awaitPaged(vm)
        vm.toggle("a")
        val paths = awaitPaged(vm).lines.filterIsInstance<TreeLine.Node>().map { it.path }
        assertEquals(listOf("a", "a/a1", "b"), paths)
    }

    @Test
    fun aRefreshKeepsThePagesAlreadyRead() {
        answers["/api/ui/tree?limit=200"] = page(listOf("a", "b"), total = 3, next = "c2")
        answers["/api/ui/tree?cursor=c2&limit=200"] = page(listOf("c"), total = 3, next = null)
        val vm = viewModel()
        awaitPaged(vm)
        vm.more("<root>")
        assertEquals(listOf("a", "b", "c"), awaitPaged(vm).lines.filterIsInstance<TreeLine.Node>().map { it.node.id })
        vm.refresh()
        repeat(200) { if (!vm.refreshing.value) return@repeat else Thread.sleep(10) }
        assertEquals(listOf("a", "b", "c"), awaitPaged(vm).lines.filterIsInstance<TreeLine.Node>().map { it.node.id })
    }
}
