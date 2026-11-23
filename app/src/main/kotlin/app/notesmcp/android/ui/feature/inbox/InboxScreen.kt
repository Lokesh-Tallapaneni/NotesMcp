package app.notesmcp.android.ui.feature.inbox

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.domain.model.InboxContent
import app.notesmcp.android.domain.model.InboxTab
import app.notesmcp.android.domain.model.SourceSummary
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.ui.common.ChangeRow
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.common.toRowContent
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.components.TabItem
import app.notesmcp.android.ui.designsystem.components.TabStrip
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.designsystem.tokens.rowMotion

/** Everything waiting for you, in one list with filter tabs, and Accept / Revert on agent changes (spec 9.2). */
@Composable
fun InboxRoute(
    viewModel: ResourceViewModel<InboxContent>,
    actions: InboxActionsViewModel,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    var tab by rememberSaveable { mutableStateOf(InboxTab.ALL.name) }
    val review by actions.state.collectAsStateWithLifecycle()
    Box(modifier) {
        ResourceRoute(viewModel, stringResource(R.string.inbox_title)) { content ->
            val selected = InboxTab.valueOf(tab)
            inboxTabs(content, selected) { tab = it.name }
            inboxSections(content, selected, onOpen, review, actions::onEvent)
        }
        ReviewToast(review.notice, actions::onEvent, Modifier.align(Alignment.BottomCenter))
    }
}

private fun LazyListScope.inboxTabs(content: InboxContent, selected: InboxTab, onTab: (InboxTab) -> Unit) {
    item(key = "tabs", contentType = "tabs") {
        val all = content.changes.size + content.sources.size + content.due.size
        TabStrip(
            tabs = listOf(
                TabItem(InboxTab.ALL.name, stringResource(R.string.inbox_tab_all), all),
                TabItem(InboxTab.CHANGES.name, stringResource(R.string.inbox_tab_changes), content.changes.size),
                TabItem(InboxTab.SOURCES.name, stringResource(R.string.inbox_tab_sources), content.sources.size),
                TabItem(InboxTab.DUE.name, stringResource(R.string.inbox_tab_due), content.due.size)
            ),
            selectedKey = selected.name,
            onSelect = { onTab(InboxTab.valueOf(it)) },
            modifier = Modifier.padding(horizontal = Spacing.lg)
        )
    }
}

internal fun LazyListScope.inboxSections(
    content: InboxContent,
    tab: InboxTab,
    onOpen: (String) -> Unit,
    review: InboxActionsUiState,
    onReview: (InboxActionsEvent) -> Unit
) {
    val changes = if (tab == InboxTab.ALL || tab == InboxTab.CHANGES) content.changes else emptyList()
    val sources = if (tab == InboxTab.ALL || tab == InboxTab.SOURCES) content.sources else emptyList()
    val due = if (tab == InboxTab.ALL || tab == InboxTab.DUE) content.due else emptyList()
    if (changes.isEmpty() && sources.isEmpty() && due.isEmpty()) {
        item(key = "empty") { MutedText(stringResource(R.string.inbox_empty)) }
    }
    changeSection(changes, onOpen, review, onReview)
    sourceSection(sources)
    dueSection(due, onOpen)
}

private fun LazyListScope.changeSection(
    changes: List<ChangeEntry>,
    onOpen: (String) -> Unit,
    review: InboxActionsUiState,
    onReview: (InboxActionsEvent) -> Unit
) {
    if (changes.isEmpty()) return
    val available = review.canWrite && review.online && !review.busy
    val explain = { onReview(InboxActionsEvent.TappedUnavailable) }
    item(key = "changes-title") {
        SectionHeader(stringResource(R.string.inbox_tab_changes), count = changes.size.toString())
        // A read-only key is not offered review at all; offline the buttons stay, dimmed, and explain themselves.
        if (review.canWrite) {
            Guarded(available, explain) {
                AppButton(
                    stringResource(R.string.inbox_accept_all),
                    { onReview(InboxActionsEvent.AcceptAll) },
                    Modifier.padding(horizontal = Spacing.lg),
                    enabled = available,
                    loading = review.busy
                )
            }
        }
    }
    items(changes.size, key = { "change:${changes[it].id}" }, contentType = { "change" }) { index ->
        val change = changes[index]
        val reviewable = review.canWrite && change.actor != review.ownLabel
        val buttons: (@Composable () -> Unit)? = if (reviewable) {
            { ReviewButtons(change.id, available, explain, onReview) }
        } else {
            null
        }
        ChangeRow(change, onClick = { onOpen(change.itemId) }, actions = buttons)
    }
}

@Composable
private fun ReviewButtons(
    changeId: Long,
    available: Boolean,
    explain: () -> Unit,
    onReview: (InboxActionsEvent) -> Unit
) {
    Row(
        Modifier.padding(horizontal = Spacing.md, vertical = Spacing.xs),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm)
    ) {
        Guarded(available, explain) {
            AppButton(
                stringResource(R.string.inbox_accept),
                { onReview(InboxActionsEvent.Accept(changeId)) },
                style = ButtonStyle.PRIMARY,
                enabled = available
            )
        }
        Guarded(available, explain) {
            AppButton(
                stringResource(R.string.inbox_revert),
                { onReview(InboxActionsEvent.Revert(changeId)) },
                enabled = available
            )
        }
    }
}

@Composable
private fun ReviewToast(notice: ReviewNotice?, onEvent: (InboxActionsEvent) -> Unit, modifier: Modifier = Modifier) {
    val text = when (notice) {
        null -> ""
        is ReviewNotice.Accepted -> stringResource(R.string.inbox_notice_accepted)
        is ReviewNotice.Reverted -> stringResource(R.string.inbox_notice_reverted)
        is ReviewNotice.AllAccepted -> stringResource(R.string.inbox_notice_all_accepted)
        is ReviewNotice.Failed -> notice.error.message()
        is ReviewNotice.Unavailable ->
            stringResource(if (notice.offline) R.string.error_needs_connection else R.string.error_view_only_key)
    }
    ToastHost(
        message = notice?.let { ToastMessage(it.id, text) },
        onDismiss = { id -> onEvent(InboxActionsEvent.DismissNotice(id)) },
        modifier = modifier
    )
}

private fun LazyListScope.sourceSection(sources: List<SourceSummary>) {
    if (sources.isEmpty()) return
    item(key = "sources-title") {
        SectionHeader(stringResource(R.string.inbox_tab_sources), count = sources.size.toString())
    }
    items(sources.size, key = { "source:${sources[it].name}" }, contentType = { "source" }) { index ->
        val source = sources[index]
        ListRow(
            RowContent(
                source.name,
                ItemStatus.OVERDUE,
                listOfNotNull(
                    source.error ?: stringResource(R.string.sources_needs_setup)
                )
            ),
            onClick = {},
            modifier = Modifier.padding(horizontal = Spacing.md)
        )
    }
}

private fun LazyListScope.dueSection(due: List<TaskSummary>, onOpen: (String) -> Unit) {
    if (due.isEmpty()) return
    item(key = "due-title") { SectionHeader(stringResource(R.string.inbox_tab_due), count = due.size.toString()) }
    items(due.size, key = { "due:${due[it].id}" }, contentType = { "task" }) { index ->
        val task = due[index]
        ListRow(task.toRowContent(), { onOpen(task.id) }, rowMotion().padding(horizontal = Spacing.md))
    }
}
