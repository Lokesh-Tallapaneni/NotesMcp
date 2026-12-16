package app.notesmcp.android.ui.feature.inbox

import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.InboxTasks
import app.notesmcp.android.ui.common.LoadMoreRow
import app.notesmcp.android.ui.common.LocalQuickAdd
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.openingFrom
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.feature.tasks.RowSelection
import app.notesmcp.android.ui.feature.tasks.SelectableTaskRow
import app.notesmcp.android.ui.feature.tasks.TaskSelecting
import app.notesmcp.android.ui.feature.tasks.WithTaskSelection
import app.notesmcp.android.ui.feature.tasks.headerFrame
import kotlinx.coroutines.launch

/**
 * The Inbox: open tasks with no project and no date, newest first, the same list the web's Inbox shows. Rows select
 * and swipe as on Tasks, so a pile can be given a project or a date at once.
 */
@Composable
fun InboxTasksRoute(
    viewModel: ResourceViewModel<InboxTasks>,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier,
    onLoadMore: suspend () -> Unit = {},
    selecting: TaskSelecting? = null
) {
    var loading by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    WithTaskSelection(selecting, viewModel, InboxTasks::tasks, modifier) { selection ->
        ResourceRoute(viewModel, stringResource(R.string.inbox_title), headerFrame = selection.headerFrame()) { inbox ->
            inboxTaskRows(inbox, onOpen, selection)
            loadMore(inbox, loading) {
                scope.launch {
                    loading = true
                    try {
                        onLoadMore()
                    } finally {
                        loading = false
                    }
                }
            }
        }
    }
}

private fun LazyListScope.loadMore(inbox: InboxTasks, loading: Boolean, onLoadMore: () -> Unit) {
    if (inbox.left > 0) {
        item(key = "load-more", contentType = "load-more") { LoadMoreRow(inbox.left, loading, onLoadMore) }
    }
}

internal fun LazyListScope.inboxTaskRows(inbox: InboxTasks, onOpen: (String) -> Unit, selection: RowSelection? = null) {
    if (inbox.tasks.isEmpty()) {
        item(key = "empty", contentType = "empty") {
            EmptyState(
                stringResource(R.string.inbox_zero),
                body = stringResource(R.string.inbox_zero_body),
                actionLabel = stringResource(R.string.empty_add_task),
                onAction = LocalQuickAdd.current?.let { add -> { add.open(asTask = true) } }
            )
        }
        return
    }
    item(key = "summary", contentType = "summary") {
        MutedText(pluralStringResource(R.plurals.inbox_need_place, inbox.total, inbox.total))
    }
    val ids = inbox.tasks.map { it.id }
    items(inbox.tasks.size, key = { inbox.tasks[it].id }, contentType = { "task" }) { index ->
        val task = inbox.tasks[index]
        SelectableTaskRow(task, selection, openingFrom(ids, onOpen))
    }
}
