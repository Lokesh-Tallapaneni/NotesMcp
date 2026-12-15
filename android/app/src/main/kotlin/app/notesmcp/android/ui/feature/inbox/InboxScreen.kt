package app.notesmcp.android.ui.feature.inbox

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.format.ChangeGroups
import app.notesmcp.android.domain.format.ChangeLine
import app.notesmcp.android.domain.format.Markdown
import app.notesmcp.android.domain.format.ReviewRuns
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.domain.model.InboxContent
import app.notesmcp.android.domain.model.InboxTab
import app.notesmcp.android.domain.model.SourceSummary
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.ui.common.ChangeRow
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.LocalServerZone
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.RepeatedChangeRow
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.common.toRowContent
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.components.TabItem
import app.notesmcp.android.ui.designsystem.components.TabStrip
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.LocalTabSlide
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.designsystem.tokens.rememberTabSlide
import app.notesmcp.android.ui.designsystem.tokens.rowMotion
import java.time.ZoneId
import java.time.ZoneOffset

/** Review: what waits for you, in one list with filter tabs, and Accept / Revert on agent changes (spec 9.2). */
@Composable
fun InboxRoute(
    viewModel: ResourceViewModel<InboxContent>,
    actions: InboxActionsViewModel,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier,
    initialTab: InboxTab = InboxTab.ALL,
    title: Int = R.string.nav_review
) {
    var tab by rememberSaveable { mutableStateOf(initialTab.name) }
    val review by actions.state.collectAsStateWithLifecycle()
    val slide = rememberTabSlide(InboxTab.valueOf(tab).ordinal)
    val zone = LocalServerZone.current ?: ZoneId.systemDefault()
    CompositionLocalProvider(LocalTabSlide provides slide.modifier) {
        Box(modifier) {
            ResourceRoute(viewModel, stringResource(title)) { content ->
                val selected = InboxTab.valueOf(tab)
                inboxTabs(content, selected) { tab = it.name }
                inboxSections(content, selected, onOpen, review, actions::onEvent, zone)
            }
            ReviewToast(review.notice, actions::onEvent, Modifier.align(Alignment.BottomCenter))
        }
    }
}

private fun LazyListScope.inboxTabs(content: InboxContent, selected: InboxTab, onTab: (InboxTab) -> Unit) {
    item(key = "tabs", contentType = "tabs") {
        val all = content.total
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
    onReview: (InboxActionsEvent) -> Unit,
    zone: ZoneId = ZoneOffset.UTC
) {
    val changes = if (tab == InboxTab.ALL || tab == InboxTab.CHANGES) content.changes else emptyList()
    val sources = if (tab == InboxTab.ALL || tab == InboxTab.SOURCES) content.sources else emptyList()
    val due = if (tab == InboxTab.ALL || tab == InboxTab.DUE) content.due else emptyList()
    if (changes.isEmpty() && sources.isEmpty() && due.isEmpty()) {
        item(key = "empty") { MutedText(stringResource(R.string.inbox_empty)) }
    }
    changeSection(content.copy(changes = changes), onOpen, review, onReview, zone)
    sourceSection(sources)
    dueSection(due, onOpen)
}

/** The changes of [inbox] the tab shows, with Keep all for every change still waiting. */
private fun LazyListScope.changeSection(
    inbox: InboxContent,
    onOpen: (String) -> Unit,
    review: InboxActionsUiState,
    onReview: (InboxActionsEvent) -> Unit,
    zone: ZoneId
) {
    val changes = inbox.changes
    val waiting = inbox.changesWaiting
    if (changes.isEmpty()) return
    val available = review.canWrite && review.online && !review.busy
    val explain = { onReview(InboxActionsEvent.TappedUnavailable) }
    item(key = "changes-title") {
        SectionHeader(stringResource(R.string.inbox_tab_changes), count = changes.size.toString())
        // A read-only key is not offered review at all; offline the buttons stay, dimmed, and explain themselves.
        if (review.canWrite) {
            Guarded(available, explain) {
                // The count says what one tap keeps, as the web's "Keep 2 changes" does.
                AppButton(
                    pluralStringResource(R.plurals.inbox_accept_all, waiting, waiting),
                    { onReview(InboxActionsEvent.AcceptAll) },
                    Modifier.padding(horizontal = Spacing.lg),
                    enabled = available,
                    loading = review.busy
                )
            }
        }
    }
    // A change you can still undo stays on its own line; the ones you cannot review group when they repeat.
    val reviewable = { change: ChangeEntry -> review.canWrite && change.actor != review.ownLabel }
    // A run of one actor's changes gets Keep n and Undo n above its first row, as on the web.
    val runs = ReviewRuns.group(changes.filter(reviewable)).filter { it.size > 1 }.associateBy { it.first().id }
    val runHead = { change: ChangeEntry ->
        runs[change.id]?.let { run -> @Composable { RunButtons(run, available, explain, onReview) } }
    }
    changeLines(ChangeGroups.group(changes, zone, reviewable), onOpen, reviewable, runHead) { change ->
        { ReviewButtons(change.id, change.itemTitle, available, explain, onReview) }
    }
}

private fun LazyListScope.changeLines(
    lines: List<ChangeLine>,
    onOpen: (String) -> Unit,
    reviewable: (ChangeEntry) -> Boolean,
    runHead: (ChangeEntry) -> (@Composable () -> Unit)?,
    reviewFor: (ChangeEntry) -> (@Composable () -> Unit)
) {
    items(
        lines.size,
        key = { index ->
            when (val line = lines[index]) {
                is ChangeLine.Single -> "change:${line.first.id}"
                is ChangeLine.Repeated -> "changes:${line.first.id}"
            }
        },
        contentType = { index -> if (lines[index] is ChangeLine.Single) "change" else "changes" }
    ) { index ->
        when (val line = lines[index]) {
            is ChangeLine.Repeated -> RepeatedChangeRow(line, LocalTabSlide.current)
            is ChangeLine.Single -> {
                val change = line.first
                val actions = if (reviewable(change)) reviewFor(change) else null
                Column {
                    runHead(change)?.invoke()
                    ChangeRow(change, onClick = {
                        onOpen(change.itemId)
                    }, modifier = LocalTabSlide.current, trailing = actions)
                }
            }
        }
    }
}

/** "claude · 6 changes" with Keep 6 and Undo 6: the whole run at once. */
@Composable
private fun RunButtons(
    run: List<ChangeEntry>,
    available: Boolean,
    explain: () -> Unit,
    onReview: (InboxActionsEvent) -> Unit
) {
    val ids = run.map { it.id }
    Row(
        Modifier.fillMaxWidth().padding(start = Spacing.lg, end = Spacing.md, top = Spacing.sm),
        horizontalArrangement = Arrangement.spacedBy(Spacing.xs),
        verticalAlignment = Alignment.CenterVertically
    ) {
        AppText(
            pluralStringResource(R.plurals.review_run_head, run.size, run.first().actor, run.size),
            Modifier.weight(1f),
            style = AppTheme.type.secondary
        )
        Guarded(available, explain) {
            AppButton(
                stringResource(R.string.review_run_keep, run.size),
                { onReview(InboxActionsEvent.ReviewRun(ids, keep = true)) },
                style = ButtonStyle.QUIET,
                enabled = available
            )
        }
        Guarded(available, explain) {
            AppButton(
                stringResource(R.string.review_run_undo, run.size),
                { onReview(InboxActionsEvent.ReviewRun(ids, keep = false)) },
                style = ButtonStyle.QUIET,
                enabled = available
            )
        }
    }
}

/**
 * Review by exception, as on the web: a change stays unless you undo it, so a row has one quiet Undo and
 * Keep all is the only Keep. The "Undone" toast's Undo puts the change back.
 */
@Composable
private fun ReviewButtons(
    changeId: Long,
    title: String,
    available: Boolean,
    explain: () -> Unit,
    onReview: (InboxActionsEvent) -> Unit
) {
    Guarded(available, explain) {
        AppButton(
            stringResource(R.string.inbox_revert),
            { onReview(InboxActionsEvent.Revert(changeId, title)) },
            style = ButtonStyle.QUIET,
            enabled = available
        )
    }
}

@Composable
private fun ReviewToast(notice: ReviewNotice?, onEvent: (InboxActionsEvent) -> Unit, modifier: Modifier = Modifier) {
    val text = when (notice) {
        null -> ""
        is ReviewNotice.Accepted ->
            reviewed(R.string.inbox_notice_accepted, R.string.inbox_notice_kept_item, notice.title)
        is ReviewNotice.Reverted ->
            reviewed(R.string.inbox_notice_reverted, R.string.inbox_notice_undone_item, notice.title)
        is ReviewNotice.AllAccepted -> stringResource(R.string.inbox_notice_all_accepted)
        is ReviewNotice.RunReviewed -> runText(notice)
        is ReviewNotice.Failed -> notice.error.message()
        is ReviewNotice.Unavailable ->
            stringResource(if (notice.offline) R.string.error_needs_connection else R.string.error_view_only_key)
    }
    // An Undo can itself be undone: the toast's Undo puts the changes back.
    val putBack = when (notice) {
        is ReviewNotice.Reverted -> notice.changeIds
        is ReviewNotice.RunReviewed -> notice.undone
        else -> emptyList()
    }
    val undo: (() -> Unit)? = if (putBack.isEmpty()) null else ({ onEvent(InboxActionsEvent.Restore(putBack)) })
    ToastHost(
        message = notice?.let { ToastMessage(it.id, text, undo = undo) },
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
                source.title,
                ItemStatus.OVERDUE,
                listOfNotNull(
                    source.error ?: stringResource(R.string.sources_needs_setup)
                )
            ),
            onClick = {},
            modifier = LocalTabSlide.current.padding(horizontal = Spacing.md)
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

/** "Kept: Pay rent" when the change names its item, else the bare word. */
@Composable
private fun reviewed(bare: Int, named: Int, title: String): String {
    val plain = Markdown.plainTitle(title)
    return if (plain.isBlank()) stringResource(bare) else stringResource(named, plain)
}

/** "Kept 6 changes", or "Undone 4 changes; 2 failed (this item changed since)", the web's run toast. */
@Composable
private fun runText(notice: ReviewNotice.RunReviewed): String {
    val head = pluralStringResource(
        if (notice.kept) R.plurals.review_run_kept else R.plurals.review_run_undone,
        notice.done,
        notice.done
    )
    val error = notice.firstError ?: return head
    return head + stringResource(R.string.review_run_failed, notice.failed, error.message())
}
