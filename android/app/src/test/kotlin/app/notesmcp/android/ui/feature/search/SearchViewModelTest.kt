package app.notesmcp.android.ui.feature.search

import androidx.lifecycle.SavedStateHandle
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.SearchRepository
import app.notesmcp.android.domain.model.JumpTarget
import app.notesmcp.android.domain.model.NoteSummary
import app.notesmcp.android.domain.model.PaletteEntry
import app.notesmcp.android.domain.model.RecordHit
import app.notesmcp.android.domain.model.RecordMatches
import app.notesmcp.android.domain.model.SearchResults
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.launchIn
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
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
class SearchViewModelTest {
    private class FakeSearch : SearchRepository {
        val queries = mutableListOf<String>()
        var result: AppResult<SearchResults> = AppResult.Success(SearchResults(emptyList(), emptyList(), false))

        var gate: CompletableDeferred<Unit>? = null

        override suspend fun search(text: String): AppResult<SearchResults> {
            queries += text
            gate?.await()
            return result
        }

        override suspend fun savedTitles(text: String, limit: Int): List<NoteSummary> = emptyList()

        val pages = mutableListOf<Pair<String, String>>()
        var nextPage: AppResult<RecordMatches> = AppResult.Success(RecordMatches(emptyList(), 0))

        override suspend fun moreRecords(text: String, cursor: String): AppResult<RecordMatches> {
            pages += text to cursor
            return nextPage
        }
    }

    private val search = FakeSearch()
    private lateinit var viewModel: SearchViewModel

    @Before
    fun setUp() {
        Dispatchers.setMain(StandardTestDispatcher())
        viewModel = SearchViewModel(search)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    private fun TestScope.observe(): () -> SearchUiState {
        viewModel.state.onEach { }.launchIn(backgroundScope)
        runCurrent()
        return { viewModel.state.value }
    }

    private val note = NoteSummary("n1", "Payments", "", "2026-11-13T00:00:00+00:00", "local", false, false, false)

    @Test
    fun `idle until something is typed`() = runTest {
        assertEquals(SearchUiState.Idle, observe()())
        assertTrue(search.queries.isEmpty())
    }

    @Test
    fun `results arrive after the typing pause`() = runTest {
        search.result = AppResult.Success(SearchResults(listOf(note), emptyList(), false))
        val state = observe()
        viewModel.onTextChanged("pay")
        advanceTimeBy(299)
        runCurrent()
        assertEquals(SearchUiState.Idle, state())
        advanceTimeBy(2)
        runCurrent()
        assertEquals(listOf(note), (state() as SearchUiState.Results).results.items)
    }

    @Test
    fun `coming back to the results asks again and swaps them without a loading state`() = runTest {
        search.result = AppResult.Success(SearchResults(listOf(note), emptyList(), false))
        val seen = mutableListOf<SearchUiState>()
        viewModel.state.onEach { seen += it }.launchIn(backgroundScope)
        viewModel.onTextChanged("pay")
        advanceTimeBy(400)
        runCurrent()
        // The item was renamed on its own page; the search answer is the server's, not saved here.
        val renamed = note.copy(title = "Payments due")
        search.result = AppResult.Success(SearchResults(listOf(renamed), emptyList(), false))
        seen.clear()
        viewModel.refreshShown()
        runCurrent()
        assertEquals(listOf("pay", "pay"), search.queries)
        assertEquals(listOf(renamed), (viewModel.state.value as SearchUiState.Results).results.items)
        assertTrue(seen.none { it is SearchUiState.Loading })
    }

    @Test
    fun `nothing is asked again when no results are shown`() = runTest {
        observe()
        viewModel.refreshShown()
        runCurrent()
        assertTrue(search.queries.isEmpty())
    }

    @Test
    fun `fast typing asks the server once`() = runTest {
        observe()
        "payments".forEachIndexed { index, _ ->
            viewModel.onTextChanged("payments".take(index + 1))
            advanceTimeBy(50)
        }
        advanceTimeBy(400)
        runCurrent()
        assertEquals(listOf("payments"), search.queries)
    }

    @Test
    fun `retry asks again for the same words and shows the new answer`() = runTest {
        search.result = AppResult.Failure(AppError.RateLimited(10))
        val state = observe()
        viewModel.onTextChanged("pay")
        advanceTimeBy(400)
        runCurrent()
        assertTrue(state() is SearchUiState.Error)
        search.result = AppResult.Success(SearchResults(listOf(note), emptyList(), false))
        viewModel.retry()
        runCurrent()
        assertEquals(listOf("pay", "pay"), search.queries)
        assertEquals(listOf(note), (state() as SearchUiState.Results).results.items)
    }

    @Test
    fun `typing the same words again does not search again`() = runTest {
        observe()
        viewModel.onTextChanged("pay")
        advanceTimeBy(400)
        runCurrent()
        viewModel.onTextChanged("pay ")
        advanceTimeBy(400)
        runCurrent()
        assertEquals(listOf("pay"), search.queries)
    }

    @Test
    fun `retry with nothing typed stays idle and searches nothing`() = runTest {
        val state = observe()
        viewModel.retry()
        runCurrent()
        assertEquals(SearchUiState.Idle, state())
        assertTrue(search.queries.isEmpty())
    }

    @Test
    fun `clearing the box goes back to idle without a search`() = runTest {
        val state = observe()
        viewModel.onTextChanged("pay")
        advanceTimeBy(400)
        runCurrent()
        viewModel.onTextChanged("   ")
        advanceTimeBy(400)
        runCurrent()
        assertEquals(SearchUiState.Idle, state())
        assertEquals(listOf("pay"), search.queries)
    }

    @Test
    fun `a failure becomes an error state`() = runTest {
        search.result = AppResult.Failure(AppError.RateLimited(10))
        val state = observe()
        viewModel.onTextChanged("x")
        advanceTimeBy(400)
        runCurrent()
        assertEquals(SearchUiState.Error(AppError.RateLimited(10)), state())
    }

    @Test
    fun `jump targets by kind`() {
        fun entry(kind: String, id: String? = null, label: String = "L", href: String = "") =
            PaletteEntry(kind, id, label, "", href)
        assertEquals(JumpTarget.Item("i"), JumpTarget.from(entry("item", "i")))
        assertEquals(JumpTarget.Item("n"), JumpTarget.from(entry("note", "n")))
        assertEquals(JumpTarget.Project("p"), JumpTarget.from(entry("project", "p")))
        assertEquals(JumpTarget.Tag("backend"), JumpTarget.from(entry("tag", label = "#backend")))
        assertEquals(JumpTarget.Screen("/tasks"), JumpTarget.from(entry("scope", href = "/tasks")))
        assertNull(JumpTarget.from(entry("command", href = "#cmd-sync-all")))
        assertNull(JumpTarget.from(entry("item", id = null)))
        assertNull(JumpTarget.from(entry("scope", href = "javascript:alert(1)")))
    }

    @Test
    fun `pressing Search keeps the text as a recent search`() = runTest {
        val kept = MutableStateFlow(listOf("rent"))
        val model = SearchViewModel(search, kept) { kept.value = it }
        model.onTextChanged("pay")
        model.rememberSearch()
        assertEquals(listOf("pay", "rent"), kept.value)
    }

    @Test
    fun `nothing typed keeps nothing`() = runTest {
        var saves = 0
        val model = SearchViewModel(search, MutableStateFlow(emptyList())) { saves++ }
        model.rememberSearch()
        assertEquals(0, saves)
    }

    private fun record(n: Int) = RecordHit("r$n", "Engineer $n", "Job", "p1", "Job hunt")

    private fun TestScope.searchedRecords(): () -> SearchUiState {
        val found = SearchResults(
            emptyList(),
            emptyList(),
            false,
            records = listOf(record(1)),
            recordsTotal = 3,
            recordsCursor = "c1"
        )
        search.result = AppResult.Success(found)
        val state = observe()
        viewModel.onTextChanged("engineer")
        advanceTimeBy(301)
        runCurrent()
        return state
    }

    @Test
    fun `more records come in below the ones shown`() = runTest {
        val state = searchedRecords()
        search.nextPage = AppResult.Success(RecordMatches(listOf(record(2), record(3)), 3, nextCursor = null))
        viewModel.showMoreRecords()
        runCurrent()
        val shown = state() as SearchUiState.Results
        assertEquals(listOf("r1", "r2", "r3"), shown.results.records.map { it.id })
        assertNull(shown.results.recordsCursor)
        assertEquals(listOf("engineer" to "c1"), search.pages)
    }

    @Test
    fun `a page that fails keeps the rows and says why`() = runTest {
        val state = searchedRecords()
        search.nextPage = AppResult.Failure(AppError.ServerNotAnswering)
        viewModel.showMoreRecords()
        runCurrent()
        val shown = state() as SearchUiState.Results
        assertEquals(listOf("r1"), shown.results.records.map { it.id })
        assertEquals(AppError.ServerNotAnswering, shown.moreError)
        assertEquals("c1", shown.results.recordsCursor)
    }

    @Test
    fun `a new search drops the pages added to the last one`() = runTest {
        val state = searchedRecords()
        search.nextPage = AppResult.Success(RecordMatches(listOf(record(2)), 3, nextCursor = "c2"))
        viewModel.showMoreRecords()
        runCurrent()
        search.result = AppResult.Success(SearchResults(listOf(note), emptyList(), false))
        viewModel.onTextChanged("pay")
        advanceTimeBy(301)
        runCurrent()
        val shown = state() as SearchUiState.Results
        assertEquals(listOf(note), shown.results.items)
        assertTrue(shown.results.records.isEmpty())
    }

    @Test
    fun `a refined search keeps the results on screen while the newer answer comes`() = runTest {
        val read = observe()
        search.result = AppResult.Success(SearchResults(listOf(note), emptyList(), false))
        viewModel.onTextChanged("pay")
        advanceTimeBy(DEBOUNCE + 1)
        runCurrent()
        val first = read() as SearchUiState.Results
        val gate = CompletableDeferred<Unit>()
        search.gate = gate
        viewModel.onTextChanged("paym")
        advanceTimeBy(DEBOUNCE + 1)
        runCurrent()
        val waiting = read() as SearchUiState.Results
        assertTrue(waiting.searching)
        assertEquals(first.results, waiting.results)
        gate.complete(Unit)
        runCurrent()
        assertFalse((read() as SearchUiState.Results).searching)
    }

    @Test
    fun `the first search shows placeholders and a cleared box shows nothing to keep`() = runTest {
        val read = observe()
        search.gate = CompletableDeferred()
        viewModel.onTextChanged("pay")
        advanceTimeBy(DEBOUNCE + 1)
        runCurrent()
        assertEquals(SearchUiState.Loading, read())
    }

    @Test
    fun `what is typed survives the process being stopped`() {
        val saved = SavedStateHandle()
        SearchViewModel(search, savedState = saved).onTextChanged("invoice")
        assertEquals("invoice", SearchViewModel(search, savedState = saved).text.value)
    }

    private companion object {
        const val DEBOUNCE = 300L
    }
}
