package app.notesmcp.android.ui.feature.search

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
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

private const val DEBOUNCE_MS = 300L
private const val STOP_TIMEOUT_MS = 5_000L

sealed interface SearchUiState {
    /** Nothing typed yet. */
    data object Idle : SearchUiState

    data object Loading : SearchUiState

    data class Results(val results: SearchResults) : SearchUiState

    data class Error(val error: AppError) : SearchUiState
}

/** Search and Jump in one box: results follow the typing after a short pause. */
@OptIn(FlowPreview::class, ExperimentalCoroutinesApi::class)
class SearchViewModel(
    private val repository: SearchRepository,
    /** Recent searches and where to keep them; the item picker passes none. */
    val recent: StateFlow<List<String>> = MutableStateFlow(emptyList()),
    private val saveRecent: (List<String>) -> Unit = {}
) : ViewModel() {
    private val mutableText = MutableStateFlow("")
    val text: StateFlow<String> = mutableText

    private val retries = MutableStateFlow(0)

    val state: StateFlow<SearchUiState> = combine(
        mutableText.debounce(DEBOUNCE_MS).map { it.trim() }.distinctUntilChanged(),
        retries
    ) { query, _ -> query }
        .flatMapLatest { query ->
            flow {
                if (query.isEmpty()) {
                    emit(SearchUiState.Idle)
                } else {
                    emit(SearchUiState.Loading)
                    emit(
                        when (val result = repository.search(query)) {
                            is AppResult.Success -> SearchUiState.Results(result.value)
                            is AppResult.Failure -> SearchUiState.Error(result.error)
                        }
                    )
                }
            }
        }
        .stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), SearchUiState.Idle)

    fun onTextChanged(value: String) {
        mutableText.value = value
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
