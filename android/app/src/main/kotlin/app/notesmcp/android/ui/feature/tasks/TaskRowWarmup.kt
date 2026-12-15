package app.notesmcp.android.ui.feature.tasks

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.data.outbox.isLocalRef
import app.notesmcp.android.ui.common.LocalServerZone
import app.notesmcp.android.ui.common.RowWords
import app.notesmcp.android.ui.common.rowContent
import app.notesmcp.android.ui.common.rowDayFormatter
import app.notesmcp.android.ui.designsystem.components.LocalSourceCount
import app.notesmcp.android.ui.designsystem.components.LocalSources
import app.notesmcp.android.ui.designsystem.components.RowTextCache
import app.notesmcp.android.ui.designsystem.components.rowStyles
import app.notesmcp.android.ui.designsystem.components.rowText
import app.notesmcp.android.ui.designsystem.components.showsSourceTag
import app.notesmcp.android.ui.designsystem.components.warmRow
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.withContext

/** Rows measured ahead of showing a new list: more than a screenful at the smallest font. */
private const val WARM_ROWS = 30

/**
 * The state the list shows. When the rows change, the first [WARM_ROWS] rows' text is measured into [cache] on [work]
 * first, so the frame that shows the new list only draws; a newer state cancels an older warm-up. Without [work] (or
 * before any row has been drawn) the state is shown at once. [canComplete] says whether open rows get the circle,
 * which narrows their text.
 */
@Composable
internal fun warmedState(
    state: TasksUiState,
    cache: RowTextCache,
    work: CoroutineDispatcher?,
    canComplete: () -> Boolean
): TasksUiState {
    var shown by remember { mutableStateOf(state) }
    val words = RowWords(LocalContext.current.resources, LocalServerZone.current, rowDayFormatter())
    val density = LocalDensity.current
    val sources = showsSourceTag(LocalSourceCount.current)
    val catalog = LocalSources.current
    val pending = stringResource(R.string.row_pending_badge)
    val open = rowStyles(done = false)
    val done = rowStyles(done = true)
    LaunchedEffect(state) {
        val rows = (state as? TasksUiState.Content)?.rows?.takeIf { it !== (shown as? TasksUiState.Content)?.rows }
        val ready = work != null && cache.rowWidth > 0
        if (ready && rows != null) {
            val circles = canComplete()
            withContext(checkNotNull(work)) {
                rows.take(WARM_ROWS).forEach { task ->
                    val content = task.rowContent(words)
                    val text = rowText(content, content.source != null && sources, pending, catalog)
                    val circle = circles && !content.done && !isLocalRef(task.id)
                    warmRow(cache, text, if (content.done) done else open, density, circle)
                }
            }
        }
        shown = state
    }
    return shown
}
