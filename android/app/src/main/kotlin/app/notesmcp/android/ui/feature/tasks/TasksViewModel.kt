package app.notesmcp.android.ui.feature.tasks

import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.errorOrNull
import app.notesmcp.android.core.result.getOrNull
import app.notesmcp.android.core.result.map
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.data.repository.TaskRepository
import app.notesmcp.android.data.sync.RefreshTarget
import app.notesmcp.android.data.sync.SyncScheduler
import app.notesmcp.android.domain.freshness.Freshness
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.task.TaskFilters
import app.notesmcp.android.domain.task.TaskGroup
import app.notesmcp.android.domain.task.TaskListLimits
import app.notesmcp.android.domain.task.TaskOrder
import app.notesmcp.android.domain.task.TaskQuery
import app.notesmcp.android.domain.task.TaskSearchPage
import app.notesmcp.android.domain.task.TaskSections
import app.notesmcp.android.domain.task.TaskTab
import app.notesmcp.android.domain.time.ServerDay
import app.notesmcp.android.ui.common.RefreshState
import app.notesmcp.android.ui.common.inlineNoticeOrNull
import app.notesmcp.android.ui.common.minuteTicker
import java.time.Instant
import kotlinx.coroutines.FlowPreview
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.debounce
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

private const val STOP_TIMEOUT_MS = 5_000L

/** The list follows the filter box once typing pauses this long, so each keystroke does not refilter it. */
const val FILTER_DEBOUNCE_MS = 200L

@OptIn(FlowPreview::class)
class TasksViewModel(
    private val repository: TaskRepository,
    private val scheduler: SyncScheduler,
    private val clock: AppClock,
    private val serverTimezone: () -> String?,
    private val savedState: SavedStateHandle = SavedStateHandle(),
    /** The name set in Settings: local tasks under it count as mine. */
    myName: Flow<String> = flowOf("")
) : ViewModel() {
    private val refresh = MutableStateFlow(RefreshState())

    /** The tab, filter and switches survive the process being killed. */
    private val query = MutableStateFlow(savedQuery(savedState))

    private val typed = MutableStateFlow(query.value.text)

    /**
     * The server's matches for the current filter text; null without text or when it could not be asked (offline).
     * Declared before `init`: its collector runs at once on the app's immediate main dispatcher.
     */
    private val search = MutableStateFlow<TaskSearchPage?>(null)

    /** The filter text the rows follow: it changes when the server's matches (or the offline fallback) are ready. */
    private val appliedText = MutableStateFlow(query.value.text.trim())

    /** The filter text as typed, for the box itself; the rows follow it after [FILTER_DEBOUNCE_MS]. */
    val filterText: StateFlow<String> = typed

    init {
        viewModelScope.launch { query.collect { saveQuery(savedState, it) } }
        viewModelScope.launch {
            typed.debounce(FILTER_DEBOUNCE_MS).collect { text ->
                if (text != query.value.text) query.update { it.copy(text = text) }
            }
        }
        // The text (and Show done) goes to the server, so a filter covers every task, not only the rows read so far.
        viewModelScope.launch {
            query.map { it.text.trim() to it.showDone }.distinctUntilChanged().collectLatest { (text, done) ->
                val found = if (text.isBlank()) null else repository.search(text, done).getOrNull()
                // One swap of the list per filter: the new text applies together with its matches.
                search.value = found
                appliedText.value = text
            }
        }
    }

    val state: StateFlow<TasksUiState> = combine(
        combine(repository.observe(), repository.observeLimits(), myName, ::TaskList),
        repository.lastUpdated(),
        refresh,
        combine(query, search, appliedText) { current, found, applied -> current.copy(text = applied) to found },
        minuteTicker()
    ) { tasks, lastUpdated, refreshState, (currentQuery, found), _ ->
        toUiState(tasks.searched(found, currentQuery.text), lastUpdated, refreshState, currentQuery)
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(STOP_TIMEOUT_MS), TasksUiState.Loading)

    fun onEvent(event: TasksUiEvent) {
        when (event) {
            TasksUiEvent.Refresh -> viewModelScope.launch {
                refresh.update { it.copy(refreshing = true) }
                val result = scheduler.refreshNow(RefreshTarget.TASKS)
                refresh.value = RefreshState(refreshing = false, error = result.errorOrNull())
            }
            TasksUiEvent.LoadMore -> viewModelScope.launch {
                refresh.update { it.copy(refreshing = true) }
                val found = search.value
                val result = if (found != null && found.nextOffset != null) {
                    repository.search(found.text, query.value.showDone, found).map { search.value = it }
                } else {
                    repository.loadMore()
                }
                refresh.value = RefreshState(refreshing = false, error = result.errorOrNull())
            }
            is TasksUiEvent.SelectTab -> query.update { it.copy(tab = event.tab) }
            is TasksUiEvent.FilterChanged -> typed.value = event.text
            is TasksUiEvent.ShowDoneChanged -> query.update { it.copy(showDone = event.show) }
            is TasksUiEvent.MineChanged -> query.update { it.copy(mine = event.mine) }
            is TasksUiEvent.GroupChanged -> query.update { it.copy(group = event.group) }
            is TasksUiEvent.OrderChanged -> query.update { it.copy(order = event.order) }
            is TasksUiEvent.ViewApplied -> {
                query.value = event.query
                typed.value = event.query.text
            }
        }
    }

    suspend fun keepFresh() {
        scheduler.keepFresh(RefreshTarget.TASKS) { result ->
            refresh.value = RefreshState(refreshing = false, error = result.errorOrNull())
        }
    }

    private fun toUiState(
        list: TaskList,
        lastUpdated: Instant?,
        refreshState: RefreshState,
        currentQuery: TaskQuery
    ): TasksUiState {
        val now = clock.now()
        if (lastUpdated == null) {
            return refreshState.error?.let { TasksUiState.Error(it) } ?: TasksUiState.Loading
        }
        val tasks = list.tasks
        val timezone = serverTimezone()
        val today = ServerDay.today(now, timezone)
        val zone = ServerDay.zoneOf(timezone)
        // Rows the server already matched by text are only narrowed by tab, done and mine here.
        val local = if (list.searched) currentQuery.copy(text = "") else currentQuery
        val rows = TaskFilters.apply(tasks, local, today, zone, list.myName)
        return TasksUiState.Content(
            totals = TaskFilters.totals(tasks, list.limits),
            tabs = TaskFilters.tabCounts(tasks, today, zone, list.limits).map { (tab, count) -> TabCount(tab, count) },
            query = currentQuery,
            rows = rows,
            sections = TaskSections.of(rows, currentQuery.group, today, zone),
            hasAnyTasks = tasks.isNotEmpty(),
            freshness = Freshness.of(lastUpdated, now),
            refreshing = refreshState.refreshing,
            refreshError = refreshState.error?.inlineNoticeOrNull(),
            truncated = list.limits?.truncated == true,
            moreLeft = moreLeft(tasks, list.limits),
            mineAvailable = list.myName.isNotBlank() || tasks.any { it.assignedToMe }
        )
    }
}

/** Open tasks the server holds beyond the listed ones, when it pages and more can be read. */
internal fun moreLeft(tasks: List<TaskSummary>, limits: TaskListLimits?): Int {
    val total = limits?.openTotal ?: return 0
    if (!limits.moreOpen) return 0
    return (total - tasks.count { !it.done && !it.pending }).coerceAtLeast(0)
}

private data class TaskList(
    val tasks: List<TaskSummary>,
    val limits: TaskListLimits?,
    val myName: String = "",
    /** The server matched the filter text; [tasks] are its matches and the text is not applied again here. */
    val searched: Boolean = false
) {
    /** With the server's matches for [text], list those (pending local rows first) with their counts. */
    fun searched(found: TaskSearchPage?, text: String): TaskList {
        if (found == null || found.text != text.trim()) return this
        val pending = tasks.filter { it.pending }
        val limits = TaskListLimits(
            doneTotal = limits?.doneTotal ?: 0,
            truncated = found.nextOffset != null,
            tabCounts = found.tabCounts,
            openTotal = found.total,
            moreOpen = found.nextOffset != null
        )
        return copy(tasks = pending + found.rows, limits = limits, searched = true)
    }
}

private const val SAVED_TAB = "tasks.tab"
private const val SAVED_TEXT = "tasks.text"
private const val SAVED_SHOW_DONE = "tasks.showDone"
private const val SAVED_GROUP = "tasks.group"
private const val SAVED_ORDER = "tasks.order"
private const val SAVED_MINE = "tasks.mine"

internal fun savedQuery(state: SavedStateHandle): TaskQuery {
    val default = TaskQuery()
    return TaskQuery(
        tab = state.enumOf<TaskTab>(SAVED_TAB) ?: default.tab,
        text = state.get<String>(SAVED_TEXT) ?: default.text,
        showDone = state.get<Boolean>(SAVED_SHOW_DONE) ?: default.showDone,
        group = state.enumOf<TaskGroup>(SAVED_GROUP) ?: default.group,
        order = state.enumOf<TaskOrder>(SAVED_ORDER) ?: default.order,
        mine = state.get<Boolean>(SAVED_MINE) ?: default.mine
    )
}

/** An unknown name (an older or newer app wrote it) is no choice, so the default applies. */
private inline fun <reified E : Enum<E>> SavedStateHandle.enumOf(key: String): E? =
    get<String>(key)?.let { name -> enumValues<E>().firstOrNull { it.name == name } }

private fun saveQuery(state: SavedStateHandle, query: TaskQuery) {
    state[SAVED_TAB] = query.tab.name
    state[SAVED_TEXT] = query.text
    state[SAVED_SHOW_DONE] = query.showDone
    state[SAVED_GROUP] = query.group.name
    state[SAVED_ORDER] = query.order.name
    state[SAVED_MINE] = query.mine
}
