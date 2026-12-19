package app.notesmcp.android.ui.feature.review

import androidx.compose.foundation.layout.Box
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
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.format.ChangeGroups
import app.notesmcp.android.domain.format.ChangeLine
import app.notesmcp.android.domain.format.Markdown
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.domain.model.ReviewContent
import app.notesmcp.android.domain.model.ReviewTab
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
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.components.SwipeChoice
import app.notesmcp.android.ui.designsystem.components.SwipeRow
import app.notesmcp.android.ui.designsystem.components.TabItem
import app.notesmcp.android.ui.designsystem.components.TabStrip
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.tokens.LocalTabSlide
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.designsystem.tokens.rememberTabSlide
import app.notesmcp.android.ui.designsystem.tokens.rowMotion
import java.time.ZoneId
import java.time.ZoneOffset

/** Review: what waits for you, in one list with filter tabs, and Accept / Revert on agent changes (spec 9.2). */
@Composable
fun ReviewRoute(
    viewModel: ResourceViewModel<ReviewContent>,
    actions: ReviewActionsViewModel,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier,
    initialTab: ReviewTab = ReviewTab.ALL,
    title: Int = R.string.nav_review,
    onOpenSources: () -> Unit = {}
) {
    var tab by rememberSaveable { mutableStateOf(initialTab.name) }
    val review by actions.state.collectAsStateWithLifecycle()
    val slide = rememberTabSlide(ReviewTab.valueOf(tab).ordinal)
    val zone = LocalServerZone.current ?: ZoneId.systemDefault()
    CompositionLocalProvider(LocalTabSlide provides slide.modifier) {
        Box(modifier) {
            ResourceRoute(viewModel, stringResource(title)) { content ->
                val selected = ReviewTab.valueOf(tab)
                reviewTabs(content, selected) { tab = it.name }
                reviewSections(content, selected, onOpen, review, actions::onEvent, zone, onOpenSources)
            }
            ReviewToast(review.notice, actions::onEvent, Modifier.align(Alignment.BottomCenter))
        }
    }
}

private fun LazyListScope.reviewTabs(content: ReviewContent, selected: ReviewTab, onTab: (ReviewTab) -> Unit) {
    item(key = "tabs", contentType = "tabs") {
        val all = content.total
        TabStrip(
            tabs = listOf(
                TabItem(ReviewTab.ALL.name, stringResource(R.string.inbox_tab_all), all),
                TabItem(ReviewTab.CHANGES.name, stringResource(R.string.inbox_tab_changes), content.changes.size),
                TabItem(ReviewTab.SOURCES.name, stringResource(R.string.inbox_tab_sources), content.sources.size),
                TabItem(ReviewTab.DUE.name, stringResource(R.string.inbox_tab_due), content.due.size)
            ),
            selectedKey = selected.name,
            onSelect = { onTab(ReviewTab.valueOf(it)) },
            modifier = Modifier.padding(horizontal = Spacing.lg)
        )
    }
}

internal fun LazyListScope.reviewSections(
    content: ReviewContent,
    tab: ReviewTab,
    onOpen: (String) -> Unit,
    review: ReviewActionsUiState,
    onReview: (ReviewActionsEvent) -> Unit,
    zone: ZoneId = ZoneOffset.UTC,
    onOpenSources: () -> Unit = {}
) {
    val changes = if (tab == ReviewTab.ALL || tab == ReviewTab.CHANGES) content.changes else emptyList()
    val sources = if (tab == ReviewTab.ALL || tab == ReviewTab.SOURCES) content.sources else emptyList()
    val due = if (tab == ReviewTab.ALL || tab == ReviewTab.DUE) content.due else emptyList()
    if (changes.isEmpty() && sources.isEmpty() && due.isEmpty()) {
        item(key = "empty") { MutedText(stringResource(R.string.inbox_empty)) }
    }
    // A kind's own tab already names and counts it; only All needs a heading per kind.
    val headed = tab == ReviewTab.ALL
    changesHeading(changes.size, headed)
    changeSection(content.copy(changes = changes), onOpen, review, onReview, zone)
    sourceSection(sources, headed, onOpenSources)
    dueSection(due, onOpen, headed)
}

private fun LazyListScope.changesHeading(count: Int, headed: Boolean) {
    if (!headed || count == 0) return
    item(key = "changes-title") {
        SectionHeader(stringResource(R.string.inbox_tab_changes), count = count.toString())
    }
}

/** The changes of [inbox] the tab shows, with Keep all for every change still waiting. */
private fun LazyListScope.changeSection(
    inbox: ReviewContent,
    onOpen: (String) -> Unit,
    review: ReviewActionsUiState,
    onReview: (ReviewActionsEvent) -> Unit,
    zone: ZoneId
) {
    val changes = inbox.changes
    val waiting = inbox.changesWaiting
    if (changes.isEmpty()) return
    val available = review.canWrite && review.online && !review.busy
    val explain = { onReview(ReviewActionsEvent.TappedUnavailable) }
    // A read-only key is not offered review at all; offline the buttons stay, dimmed, and explain themselves.
    if (review.canWrite) {
        item(key = "changes-keep") {
            Guarded(available, explain) {
                // The one Keep, and the primary button: the count says what one tap keeps, as the web's does.
                AppButton(
                    pluralStringResource(R.plurals.inbox_accept_all, waiting, waiting),
                    { onReview(ReviewActionsEvent.AcceptAll(changes.maxOf { it.id })) },
                    // Room from the tab strip, which it sits right under on the Changes tab.
                    Modifier.padding(start = Spacing.lg, end = Spacing.lg, top = Spacing.sm),
                    style = ButtonStyle.PRIMARY,
                    enabled = available,
                    loading = review.busy
                )
            }
        }
    }
    // A change you can still undo stays on its own line; the ones you cannot review group when they repeat.
    val reviewable = { change: ChangeEntry -> review.canWrite && change.actor != review.ownLabel }
    changeLines(ChangeGroups.group(changes, zone, reviewable), onOpen, reviewable) { change ->
        // Review by exception: a change stays unless you undo it, with the row's Undo or a swipe to the left; offline
        // either explains why nothing happened. The "Undone" toast's Undo puts it back.
        { if (available) onReview(ReviewActionsEvent.Revert(change.id, change.itemTitle)) else explain() }
    }
}

private fun LazyListScope.changeLines(
    lines: List<ChangeLine>,
    onOpen: (String) -> Unit,
    reviewable: (ChangeEntry) -> Boolean,
    undo: (ChangeEntry) -> () -> Unit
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
            is ChangeLine.Repeated -> RepeatedChangeRow(line, onOpen, LocalTabSlide.current)
            is ChangeLine.Single -> {
                val change = line.first
                val undoWord = stringResource(R.string.inbox_revert)
                val swipe = if (reviewable(change)) SwipeChoice(undoWord, undo(change)) else null
                // Undo shows on the row as on the web; the swipe stays a shortcut.
                val undoNamed = stringResource(R.string.inbox_revert_item, Markdown.plainTitle(change.itemTitle))
                SwipeRow(start = null, end = swipe, modifier = LocalTabSlide.current) {
                    ChangeRow(
                        change,
                        onClick = { onOpen(change.itemId) },
                        trailing = swipe?.let { choice ->
                            {
                                AppButton(
                                    undoWord,
                                    choice.run,
                                    Modifier.semantics { contentDescription = undoNamed },
                                    style = ButtonStyle.QUIET
                                )
                            }
                        }
                    )
                }
            }
        }
    }
}

@Composable
private fun ReviewToast(notice: ReviewNotice?, onEvent: (ReviewActionsEvent) -> Unit, modifier: Modifier = Modifier) {
    val text = when (notice) {
        null -> ""
        is ReviewNotice.Accepted ->
            reviewed(R.string.inbox_notice_accepted, R.string.inbox_notice_kept_item, notice.title)
        is ReviewNotice.Reverted ->
            reviewed(R.string.inbox_notice_reverted, R.string.inbox_notice_undone_item, notice.title)
        is ReviewNotice.AllAccepted -> stringResource(R.string.inbox_notice_all_accepted)
        is ReviewNotice.Failed -> notice.error.message()
        is ReviewNotice.Unavailable ->
            stringResource(if (notice.offline) R.string.error_needs_connection else R.string.error_view_only_key)
    }
    // An Undo can itself be undone: the toast's Undo puts the changes back.
    val putBack = when (notice) {
        is ReviewNotice.Reverted -> notice.changeIds
        else -> emptyList()
    }
    val undo: (() -> Unit)? = if (putBack.isEmpty()) null else ({ onEvent(ReviewActionsEvent.Restore(putBack)) })
    ToastHost(
        message = notice?.let { ToastMessage(it.id, text, undo = undo) },
        onDismiss = { id -> onEvent(ReviewActionsEvent.DismissNotice(id)) },
        modifier = modifier
    )
}

/** A source that needs attention opens Sources, where it is set up again; it is not an item, so it says no status. */
private fun LazyListScope.sourceSection(sources: List<SourceSummary>, headed: Boolean, onOpenSources: () -> Unit) {
    if (sources.isEmpty()) return
    if (headed) {
        item(key = "sources-title") {
            SectionHeader(stringResource(R.string.inbox_tab_sources), count = sources.size.toString())
        }
    }
    items(sources.size, key = { "source:${sources[it].name}" }, contentType = { "source" }) { index ->
        val source = sources[index]
        val problem = source.error ?: stringResource(R.string.sources_needs_setup)
        ListRow(
            RowContent(
                source.title,
                ItemStatus.OVERDUE,
                listOf(problem),
                speakable = "${source.title}, $problem",
                iconRes = R.drawable.ic_sources,
                statusSaid = false
            ),
            onClick = onOpenSources,
            modifier = LocalTabSlide.current.padding(horizontal = Spacing.md)
        )
    }
}

private fun LazyListScope.dueSection(due: List<TaskSummary>, onOpen: (String) -> Unit, headed: Boolean) {
    if (due.isEmpty()) return
    if (headed) {
        item(key = "due-title") { SectionHeader(stringResource(R.string.inbox_tab_due), count = due.size.toString()) }
    }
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
