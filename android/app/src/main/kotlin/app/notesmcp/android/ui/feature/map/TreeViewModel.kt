package app.notesmcp.android.ui.feature.map

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.core.time.AppClock
import app.notesmcp.android.core.time.SystemAppClock
import app.notesmcp.android.data.repository.TreeRepository
import app.notesmcp.android.data.sync.FRESH_ENOUGH_MS
import app.notesmcp.android.domain.freshness.Freshness
import app.notesmcp.android.domain.model.TreeLevel
import app.notesmcp.android.domain.model.TreeNode
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

/** The key of the "No parent" level (top-level items without children). */
const val LOOSE = "<loose>"

/** One line of the paged tree: an item, a "N more" row for a level, or the "No parent" row. */
sealed interface TreeLine {
    /** [path] runs from the top ("a/a1"): an item under two parents has one line under each, each with its own key. */
    data class Node(val node: TreeNode, val depth: Int, val expanded: Boolean, val path: String = node.id) : TreeLine

    /** [path] is the open line it pages ("" for the top level), so two "more" rows never share a key. */
    data class More(val parent: String?, val depth: Int, val left: Int, val path: String = "") : TreeLine

    data class Loose(val count: Int, val expanded: Boolean) : TreeLine
}

/** Paged when the server has `/tree`; [Fallback] shows the saved whole tree (offline, or an older server). */
sealed interface TreeUiState {
    data object Loading : TreeUiState

    data object Fallback : TreeUiState

    /** The first level could not be read (and no saved tree stands in): say why, and let the reader retry. */
    data class Failed(val error: AppError) : TreeUiState

    data class Paged(
        val lines: List<TreeLine>,
        val loading: Set<String>,
        val error: AppError?,
        /** How old the first level is, for the footer every list ends with. */
        val freshness: Freshness = Freshness.Never
    ) : TreeUiState
}

/** Top-level items with children first; each opens on demand, a page at a time. */
class TreeViewModel(private val repository: TreeRepository, private val clock: AppClock = SystemAppClock) :
    ViewModel() {
    private val levels = MutableStateFlow<Map<String, TreeLevel>>(emptyMap())
    private val expanded = MutableStateFlow<Set<String>>(emptySet())
    private val loading = MutableStateFlow<Set<String>>(emptySet())
    private val mode = MutableStateFlow<TreeUiState>(TreeUiState.Loading)

    private val refreshingNow = MutableStateFlow(false)
    private var readAt: java.time.Instant? = null

    val state: StateFlow<TreeUiState> = mode

    /** True while [refresh] is reading; the tree on screen stays until the new data is in. */
    val refreshing: StateFlow<Boolean> = refreshingNow

    init {
        viewModelScope.launch { load(ROOT, previous = null) }
    }

    /** Reads the first level again after it failed. */
    fun retry() {
        mode.value = TreeUiState.Loading
        viewModelScope.launch { load(ROOT, previous = null) }
    }

    /**
     * Reads the first level and every open level again. What is on screen stays put until the new data arrives, and a
     * level that cannot be read keeps its old lines with the error shown above them (never an empty tree).
     */
    fun refresh() {
        if (refreshingNow.value || mode.value !is TreeUiState.Paged) return
        refreshingNow.value = true
        lastError = null
        viewModelScope.launch {
            try {
                val keys = listOf(ROOT) + expanded.value.filter { it in levels.value }
                // Each level is read back to as many items as it showed, so a refresh never undoes the paging.
                val shown = keys.associateWith { levels.value[it]?.nodes?.size ?: 0 }
                coroutineScope {
                    keys.map { async { load(it, previous = null, keepOnFailure = true, atLeast = shown.getValue(it)) } }
                        .awaitAll()
                }
            } finally {
                refreshingNow.value = false
                publish()
            }
        }
    }

    /** Called when the Tree comes on screen: reads it again only if the last read is older than [FRESH_ENOUGH_MS]. */
    fun refreshIfStale() {
        val last = readAt ?: return
        if (clock.now().toEpochMilli() - last.toEpochMilli() >= FRESH_ENOUGH_MS) refresh()
    }

    /** Opens or closes an item (or the "No parent" row), reading its first page the first time. */
    fun toggle(key: String) {
        val open = key !in expanded.value
        expanded.update { if (open) it + key else it - key }
        if (open && key !in levels.value) viewModelScope.launch { load(key, previous = null) }
        publish()
    }

    /** Reads the next page of [key]'s level. */
    fun more(key: String) {
        val level = levels.value[key] ?: return
        viewModelScope.launch { load(key, level) }
    }

    private suspend fun load(key: String, previous: TreeLevel?, keepOnFailure: Boolean = false, atLeast: Int = 0) {
        loading.update { it + key }
        publish()
        val result = read(key, previous, atLeast)
        loading.update { it - key }
        when (result) {
            is AppResult.Success -> {
                levels.update { it + (key to result.value) }
                if (key == ROOT) readAt = clock.now()
            }
            is AppResult.Failure -> if (keepOnFailure) {
                lastError = result.error
            } else if (key == ROOT && previous == null && fallsBack(result.error)) {
                mode.value = TreeUiState.Fallback
                return
            } else if (key == ROOT && previous == null) {
                mode.value = TreeUiState.Failed(result.error)
                return
            } else {
                lastError = result.error
            }
        }
        publish()
    }

    private var lastError: AppError? = null

    /** The next page of [key]'s level, or the level again from its start up to [atLeast] items. */
    private suspend fun read(key: String, previous: TreeLevel?, atLeast: Int): AppResult<TreeLevel> {
        val parent = key.takeUnless { it == ROOT || it == LOOSE }
        return if (previous == null && atLeast > 0) {
            repository.levelAgain(parent, loose = key == LOOSE, atLeast = atLeast)
        } else {
            repository.level(parent, loose = key == LOOSE, previous = previous)
        }
    }

    /** An older server has no `/tree` (route missing); offline the saved whole tree still reads. */
    private fun fallsBack(error: AppError) = error == AppError.RouteMissing || error == AppError.Offline

    private fun publish() {
        if (mode.value == TreeUiState.Fallback || mode.value is TreeUiState.Failed) return
        val root = levels.value[ROOT] ?: return
        val lines = mutableListOf<TreeLine>()
        addLevel(lines, ROOT, root, depth = 0, path = "")
        root.looseTotal?.takeIf { it > 0 }?.let { count ->
            val open = LOOSE in expanded.value
            lines += TreeLine.Loose(count, open)
            levels.value[LOOSE]?.takeIf { open }?.let { addLevel(lines, LOOSE, it, depth = 1, path = LOOSE) }
        }
        mode.value = TreeUiState.Paged(lines, loading.value, lastError, Freshness.of(readAt, clock.now()))
    }

    private fun addLevel(lines: MutableList<TreeLine>, key: String, level: TreeLevel, depth: Int, path: String) {
        level.nodes.forEach { node ->
            val open = node.id in expanded.value
            val nodePath = if (path.isEmpty()) node.id else "$path/${node.id}"
            lines += TreeLine.Node(node, depth, open, nodePath)
            val children = levels.value[node.id]
            if (open && children != null) addLevel(lines, node.id, children, depth + 1, nodePath)
        }
        if (level.nextCursor != null) {
            val left = (level.total - level.nodes.size).coerceAtLeast(0)
            lines += TreeLine.More(key.takeUnless { it == ROOT }, depth, left, path)
        }
    }

    private companion object {
        const val ROOT = "<root>"
    }
}
