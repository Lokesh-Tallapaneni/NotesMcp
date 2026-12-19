package app.notesmcp.android.ui.feature.search

import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.result.getOrNull
import app.notesmcp.android.data.repository.SearchRepository
import app.notesmcp.android.domain.model.SearchResults
import app.notesmcp.android.domain.search.RecentSearches
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.FlowPreview
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.debounce
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.flatMapLatest
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

private const val DEBOUNCE_MS = 300L
private const val STOP_TIMEOUT_MS = 5_000L
private const val TEXT_KEY = "search.text"

sealed interface SearchUiState {
    /** Nothing typed yet. */
    data object Idle : SearchUiState

    data object Loading : SearchUiState

    /**
     * [loadingMore] while the next page of records is asked for; [moreError] when that failed; [searching] while a
     * newer query is asked for, these results staying on screen until its answer replaces them.
     */
    data class Results(
        val results: SearchResults,
        val loadingMore: Boolean = false,
        val moreError: AppError? = null,
        val searching: Boolean = false
    ) : SearchUiState

    data class Error(val error: AppError) : SearchUiState
}

/** Search and Jump in one box: results follow the typing after a short pause. */
@OptIn(FlowPreview::class, ExperimentalCoroutinesApi::class)
class SearchViewModel(
    private val repository: SearchRepository,
    /** Recent searches and where to keep them; the item picker passes none. */
    val recent: StateFlow<List<String>> = MutableStateFlow(emptyList()),
    /** Keeps what is typed across process death, as Tasks keeps its query. */
    private val savedState: SavedStateHandle = SavedStateHandle(),
    private val saveRecent: (List<String>) -> Unit = {}
) : ViewModel() {
    private val mutableText = MutableStateFlow(savedState.get<String>(TEXT_KEY).orEmpty())
    val text: StateFlow<String> = mutableText

    private val retries = MutableStateFlow(0)

    /** Records paged in after a search, kept for the search they extend; a new search drops them. */
    private data class MoreRecords(
        val origin: SearchResults,
        val shown: SearchResults,
        val loading: Boolean = false,
        val error: AppError? = null
    )

    private val more = MutableStateFlow<MoreRecords?>(null)

    /** The last answer shown, kept on screen (dimmed) while a refined query is asked for. */
    private var lastResults: SearchUiState.Results? = null

    /** A fresh answer for the results on screen (origin to answer), asked for on coming back. */
    private val refreshed = MutableStateFlow<Pair<SearchResults, SearchResults>?>(null)

    private val found: StateFlow<SearchUiState> = combine(
        mutableText.debounce(DEBOUNCE_MS).map { it.trim() }.distinctUntilChanged(),
        retries
    ) { query, _ -> query }
        .flatMapLatest { query ->
            flow {
                if (query.isEmpty()) {
                    lastResults = null
                    emit(SearchUiState.Idle)
                } else {
                    // Only the first search shows placeholders; a refinement keeps the rows where they are.
                    emit(lastResults?.copy(searching = true) ?: SearchUiState.Loading)
                    val answer = when (val result = repository.search(query)) {
                        is AppResult.Success -> SearchUiState.Results(result.value).also { lastResults = it }
                        is AppResult.Failure -> SearchUiState.Error(result.error).also { lastResults = null }
                    }
                    emit(answer)
                }
            }
        }
        .stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), SearchUiState.Idle)

    val state: StateFlow<SearchUiState> = combine(found, more, refreshed) { base, extra, fresh ->
        val shown = (base as? SearchUiState.Results)?.results?.let { if (fresh?.first === it) fresh.second else it }
        val searching = (base as? SearchUiState.Results)?.searching == true
        when {
            shown == null -> base
            extra != null && extra.origin === shown ->
                SearchUiState.Results(extra.shown, extra.loading, extra.error, searching)
            else -> SearchUiState.Results(shown, searching = searching)
        }
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), SearchUiState.Idle)

    /** The answer on screen before any "Load more": the first one, or its refresh. */
    private fun shownResults(): SearchResults? {
        val base = (found.value as? SearchUiState.Results)?.results ?: return null
        return refreshed.value?.takeIf { it.first === base }?.second ?: base
    }

    /**
     * Asks again for the results on screen, as when coming back from an item that was changed: they
     * are the server's answer, not saved here. The rows stay until the new answer replaces them.
     */
    fun refreshShown() {
        val origin = (found.value as? SearchUiState.Results)?.results ?: return
        val text = mutableText.value.trim()
        viewModelScope.launch {
            val again = repository.search(text).getOrNull() ?: return@launch
            if ((found.value as? SearchUiState.Results)?.results !== origin) return@launch
            more.value = null
            refreshed.value = origin to again
        }
    }

    /** The next page of matching records, added below the ones shown ("Load more" under Records). */
    fun showMoreRecords() {
        val origin = shownResults() ?: return
        val current = more.value?.takeIf { it.origin === origin } ?: MoreRecords(origin, origin)
        val cursor = current.shown.recordsCursor
        if (cursor == null || current.loading) return
        more.value = current.copy(loading = true, error = null)
        viewModelScope.launch {
            val page = repository.moreRecords(mutableText.value.trim(), cursor)
            if (more.value?.origin !== origin) return@launch
            more.value = when (page) {
                is AppResult.Success -> current.copy(
                    shown = current.shown.copy(
                        records = (current.shown.records + page.value.hits).distinctBy { it.id },
                        recordsTotal = page.value.total,
                        recordsCursor = page.value.nextCursor
                    )
                )
                is AppResult.Failure -> current.copy(error = page.error)
            }
        }
    }

    fun onTextChanged(value: String) {
        mutableText.value = value
        savedState[TEXT_KEY] = value
    }

    /** Keeps what is typed as a recent search (the person pressed Search or opened a result). */
    fun rememberSearch() {
        val updated = RecentSearches.add(recent.value, mutableText.value)
        if (updated != recent.value) saveRecent(updated)
    }

    /** Asks again for the same text (the same words do not start a new search on their own). */
    fun retry() {
        retries.update { it + 1 }
    }
}
