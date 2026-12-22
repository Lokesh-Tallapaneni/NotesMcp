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
import app.notesmcp.android.domain.task.TaskSearchMerge
import app.notesmcp.android.domain.task.TaskSearchPage
import app.notesmcp.android.domain.task.TaskSections
import app.notesmcp.android.domain.task.TaskServerQuery
import app.notesmcp.android.domain.task.TaskTab
import app.notesmcp.android.domain.time.ServerDay
import app.notesmcp.android.ui.common.RefreshState
import app.notesmcp.android.ui.common.inlineNoticeOrNull
import app.notesmcp.android.ui.common.minuteTicker
import java.time.Instant
import java.time.LocalDate
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.FlowPreview
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.debounce
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

private const val STOP_TIMEOUT_MS = 5_000L

/** The list follows the filter box once typing pauses this long, so each keystroke does not refilter it. */
const val FILTER_DEBOUNCE_MS = 200L

/** After the rows follow the text, the server is asked once typing has paused this much longer (about 375 ms). */
const val SERVER_SETTLE_MS = 175L

@OptIn(FlowPreview::class)
class TasksViewModel(
    private val repository: TaskRepository,
    private val scheduler: SyncScheduler,
    private val clock: AppClock,
    private val serverTimezone: () -> String?,
    private val savedState: SavedStateHandle = SavedStateHandle(),
    /** The name set in Settings: local tasks under it count as mine. */
    myName: Flow<String> = flowOf(""),
    /** Where the list is filtered, sectioned and counted (off the main thread in the app; inline in tests). */
    work: CoroutineDispatcher? = null
) : ViewModel() {
    private val refresh = MutableStateFlow(RefreshState())

    /** The tab, filter and switches survive the process being killed. */
    private val query = MutableStateFlow(savedQuery(savedState))

    private val typed = MutableStateFlow(query.value.text)

    /**
     * The server's answer for the current filter text, or for the tab and "mine" once the saved list is cut off; null
     * when the saved rows answer the list or the server could not be asked (offline).
     * Declared before `init`: its collector runs at once on the app's immediate main dispatcher.
     */
    private val search = MutableStateFlow<TaskSearchPage?>(null)

    private val searching = MutableStateFlow(false)

    /** A server search is in flight; read by the search icon alone, so the rest of the screen is not recomposed. */
    val searchingAll: StateFlow<Boolean> = searching

    /** The filter text as typed, for the box itself; the rows follow it after [FILTER_DEBOUNCE_MS]. */
    val filterText: StateFlow<String> = typed

    init {
        viewModelScope.launch { query.collect { saveQuery(savedState, it) } }
        viewModelScope.launch {
            typed.debounce(FILTER_DEBOUNCE_MS).collect { text ->
                if (text != query.value.text) query.update { it.copy(text = text) }
            }
        }
        // The rows follow the text at once (loaded rows); the server is asked once typing has settled, for matches
        // among tasks not loaded, and at once for a tab or "mine" on a cut-off list. A newer question cancels the
        // request in flight (latest query wins).
        viewModelScope.launch {
            combine(query, repository.observeLimits()) { current, limits ->
                TaskFilters.serverQuery(current, limits?.truncated == true) to current.showDone
            }.distinctUntilChanged().collectLatest { (asked, done) ->
                if (asked == null) {
                    search.value = null
                    return@collectLatest
                }
                if (asked.text.isNotEmpty()) delay(SERVER_SETTLE_MS)
                searching.value = true
                // finally: a newer question cancels this block, and the icon must not stay dimmed.
                try {
                    search.value = repository.search(asked, done).getOrNull()
                } finally {
                    searching.value = false
                }
            }
        }
    }

    /** The server's day, emitted again only when it turns: the list is not filtered again every tick. */
    private val today = minuteTicker().map { ServerDay.today(clock.now(), serverTimezone()) }.distinctUntilChanged()

    private val derived: Flow<TasksUiState> = combine(
        combine(repository.observe(), repository.observeLimits(), myName, ::TaskList),
        repository.lastUpdated(),
        refresh,
        combine(query, search, ::Pair),
        today
    ) { tasks, lastUpdated, refreshState, (currentQuery, found), day ->
        toUiState(tasks.copy(found = found), lastUpdated, refreshState, currentQuery, day)
    }.let { flow -> work?.let { flow.flowOn(it) } ?: flow }

    /** The derived list, with only its "Updated n min ago" redone on each tick. */
    val state: StateFlow<TasksUiState> = combine(derived, repository.lastUpdated(), minuteTicker()) { ui, updated, _ ->
        if (ui is TasksUiState.Content &&
            updated != null
        ) {
            ui.copy(freshness = Freshness.of(updated, clock.now()))
        } else {
            ui
        }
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
                val result = if (found != null && found.nextCursor != null) {
                    repository.search(found.asked, query.value.showDone, found).map { search.value = it }
                } else {
                    repository.loadMore()
                }
                refresh.value = RefreshState(refreshing = false, error = result.errorOrNull())
            }
            // A row only the server matched is not saved here, so a change to it shows only in a fresh answer.
            TasksUiEvent.TasksChanged -> viewModelScope.launch {
                val found = search.value ?: return@launch
                val again = repository.search(found.asked, query.value.showDone).getOrNull() ?: return@launch
                if (search.value?.asked == found.asked) search.value = again
            }
            is TasksUiEvent.SelectTab -> query.update { it.copy(tab = event.tab) }
            is TasksUiEvent.FilterChanged -> typed.value = event.text
            is TasksUiEvent.ShowDoneChanged -> query.update { it.copy(showDone = event.show) }
            is TasksUiEvent.MineChanged -> query.update { it.copy(mine = event.mine) }
            is TasksUiEvent.GroupChanged -> query.update { it.copy(group = event.group) }
            is TasksUiEvent.BoardChanged -> query.update { it.copy(board = event.board) }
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
        currentQuery: TaskQuery,
        today: LocalDate
    ): TasksUiState {
        val now = clock.now()
        if (lastUpdated == null) {
            return refreshState.error?.let { TasksUiState.Error(it) } ?: TasksUiState.Loading
        }
        val tasks = list.tasks
        val zone = ServerDay.zoneOf(serverTimezone())
        // Rows the server already matched are only narrowed by tab, done and mine here.
        val local = TaskFilters.apply(tasks, currentQuery, today, zone, list.myName)
        val unfiltered = currentQuery.copy(text = "")
        val asked = TaskFilters.serverQuery(currentQuery, list.limits?.truncated == true)
        val merged = TaskSearchMerge.merge(local, tasks.mapTo(HashSet()) { it.id }, list.found, asked) {
            TaskFilters.apply(listOf(it), unfiltered, today, zone, list.myName).isNotEmpty()
        }
        val rows = merged.rows
        val answer = list.answerTo(asked)
        val tabCounts = answer?.tabCounts?.takeIf { it.isNotEmpty() }
            ?.let { counts -> TaskTab.entries.associateWith { counts[it] ?: 0 } }
            ?: TaskFilters.tabCounts(tasks, today, zone, list.limits)
        return TasksUiState.Content(
            totals = TaskFilters.totals(tasks, list.limits),
            tabs = tabCounts.map { (tab, count) -> TabCount(tab, count) },
            query = currentQuery,
            rows = rows,
            sections = TaskSections.of(rows, currentQuery.group, today, zone),
            hasAnyTasks = tasks.isNotEmpty(),
            freshness = Freshness.of(lastUpdated, now),
            refreshing = refreshState.refreshing,
            refreshError = refreshState.error?.inlineNoticeOrNull(),
            // The cut-off notice is about the saved rows; a list the server answered is not cut off.
            truncated = list.limits?.truncated == true && answer == null,
            moreLeft = answer?.let { moreLeft(it, rows.size) } ?: moreLeft(tasks, list.limits),
            mineAvailable = list.myName.isNotBlank() || tasks.any { it.assignedToMe }
        )
    }
}

/** Matches of the server's [answer] not yet read; the saved list's remainder is not about them. */
internal fun moreLeft(answer: TaskSearchPage, listed: Int): Int =
    if (answer.nextCursor == null) 0 else (answer.total - listed).coerceAtLeast(0)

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
    /** The server's answer for a filter text, merged into the phone's own matches ([TaskSearchMerge]). */
    val found: TaskSearchPage? = null
)

private const val SAVED_TAB = "tasks.tab"
private const val SAVED_TEXT = "tasks.text"
private const val SAVED_SHOW_DONE = "tasks.showDone"
private const val SAVED_GROUP = "tasks.group"
private const val SAVED_ORDER = "tasks.order"
private const val SAVED_MINE = "tasks.mine"
private const val SAVED_BOARD = "tasks.board"

internal fun savedQuery(state: SavedStateHandle): TaskQuery {
    val default = TaskQuery()
    return TaskQuery(
        tab = state.enumOf<TaskTab>(SAVED_TAB) ?: default.tab,
        text = state.get<String>(SAVED_TEXT) ?: default.text,
        showDone = state.get<Boolean>(SAVED_SHOW_DONE) ?: default.showDone,
        group = state.enumOf<TaskGroup>(SAVED_GROUP) ?: default.group,
        order = state.enumOf<TaskOrder>(SAVED_ORDER) ?: default.order,
        mine = state.get<Boolean>(SAVED_MINE) ?: default.mine,
        board = state.get<Boolean>(SAVED_BOARD) ?: default.board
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
    state[SAVED_BOARD] = query.board
}

/** The server's answer to this very question: it gives the tab counts and how many matches remain to load. */
private fun TaskList.answerTo(asked: TaskServerQuery?): TaskSearchPage? =
    found?.takeIf { asked != null && it.asked == asked }
