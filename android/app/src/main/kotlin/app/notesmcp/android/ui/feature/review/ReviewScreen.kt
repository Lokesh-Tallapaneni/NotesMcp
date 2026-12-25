package app.notesmcp.android.ui.feature.review

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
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
import app.notesmcp.android.ui.common.ChangeRow
import app.notesmcp.android.ui.common.Guarded
import app.notesmcp.android.ui.common.LocalServerZone
import app.notesmcp.android.ui.common.RepeatedChangeRow
import app.notesmcp.android.ui.common.ResourceRoute
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.common.SectionHeader
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.components.ListRow
import app.notesmcp.android.ui.designsystem.components.RowContent
import app.notesmcp.android.ui.designsystem.components.SwipeChoice
import app.notesmcp.android.ui.designsystem.components.SwipeRow
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage
import app.notesmcp.android.ui.designsystem.icons.ItemStatus
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import app.notesmcp.android.ui.designsystem.tokens.rowMotion
import java.time.ZoneId
import java.time.ZoneOffset

/** Review: what waits for you, in one list, with Keep and Revert on each agent change (spec 9.2). */
@Composable
fun ReviewRoute(
    viewModel: ResourceViewModel<ReviewContent>,
    actions: ReviewActionsViewModel,
    onOpen: (String) -> Unit,
    modifier: Modifier = Modifier,
    title: Int = R.string.nav_review,
    elsewhere: AlsoWaiting = AlsoWaiting(),
    onJump: (AlsoWaiting.Place) -> Unit = {}
) {
    val review by actions.state.collectAsStateWithLifecycle()
    val zone = LocalServerZone.current ?: ZoneId.systemDefault()
    Box(modifier) {
        ResourceRoute(viewModel, stringResource(title)) { content ->
            reviewSections(content, onOpen, review, actions::onEvent, zone, elsewhere, onJump)
        }
        ReviewToast(review.notice, actions::onEvent, Modifier.align(Alignment.BottomCenter))
    }
}

/**
 * What else waits for the person, on its own screen and outside Review's count, as on the web: agents'
 * messages and tool calls to answer, and sources that need setting up again.
 */
data class AlsoWaiting(val agents: Int = 0, val sources: Int = 0) {
    enum class Place { AGENTS, SOURCES }

    val any: Boolean get() = agents > 0 || sources > 0
}

internal fun LazyListScope.reviewSections(
    content: ReviewContent,
    onOpen: (String) -> Unit,
    review: ReviewActionsUiState,
    onReview: (ReviewActionsEvent) -> Unit,
    zone: ZoneId = ZoneOffset.UTC,
    elsewhere: AlsoWaiting = AlsoWaiting(),
    onJump: (AlsoWaiting.Place) -> Unit = {}
) {
    if (content.changes.isEmpty()) {
        item(key = "empty") {
            EmptyState(stringResource(R.string.review_empty), body = stringResource(R.string.review_empty_body))
        }
    }
    changeSection(content, onOpen, review, onReview, zone)
    alsoWaiting(elsewhere, onJump)
}

// Below the list, never above it, so a count changing never moves the rows.
private fun LazyListScope.alsoWaiting(elsewhere: AlsoWaiting, onJump: (AlsoWaiting.Place) -> Unit) {
    if (!elsewhere.any) return
    item(key = "also-title") { SectionHeader(stringResource(R.string.review_also_waiting)) }
    if (elsewhere.agents > 0) {
        item(key = "also:agents", contentType = "also") {
            val line = pluralStringResource(R.plurals.review_also_agents, elsewhere.agents, elsewhere.agents)
            AlsoRow(line, R.drawable.ic_agents) { onJump(AlsoWaiting.Place.AGENTS) }
        }
    }
    if (elsewhere.sources > 0) {
        item(key = "also:sources", contentType = "also") {
            val line = pluralStringResource(R.plurals.review_also_sources, elsewhere.sources, elsewhere.sources)
            AlsoRow(line, R.drawable.ic_sources) { onJump(AlsoWaiting.Place.SOURCES) }
        }
    }
}

@Composable
private fun AlsoRow(line: String, icon: Int, onClick: () -> Unit) {
    ListRow(
        RowContent(line, ItemStatus.OPEN, iconRes = icon, statusSaid = false),
        onClick = onClick,
        modifier = Modifier.padding(horizontal = Spacing.md)
    )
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
                // The primary button: the count says what one tap keeps, as the web's does.
                AppButton(
                    pluralStringResource(R.plurals.review_accept_all, waiting, waiting),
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
    // A change you can still keep or revert stays on its own line; the ones you cannot review group when they repeat.
    val reviewable = { change: ChangeEntry -> review.canWrite && change.actor != review.ownLabel }
    // Offline either choice explains why nothing happened.
    val send = { event: ReviewActionsEvent -> if (available) onReview(event) else explain() }
    changeLines(ChangeGroups.group(changes, zone, reviewable), onOpen, reviewable, send)
}

private fun LazyListScope.changeLines(
    lines: List<ChangeLine>,
    onOpen: (String) -> Unit,
    reviewable: (ChangeEntry) -> Boolean,
    send: (ReviewActionsEvent) -> Unit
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
            is ChangeLine.Repeated -> RepeatedChangeRow(line, onOpen, rowMotion())
            is ChangeLine.Single -> {
                val change = line.first
                val open = { onOpen(change.itemId) }
                if (reviewable(change)) {
                    ReviewRow(change, open, send, rowMotion())
                } else {
                    ChangeRow(change, open, rowMotion())
                }
            }
        }
    }
}

/** One change with Keep and Revert, as on the web; a swipe right keeps it and a swipe left reverts it. */
@Composable
private fun ReviewRow(
    change: ChangeEntry,
    onOpen: () -> Unit,
    send: (ReviewActionsEvent) -> Unit,
    modifier: Modifier = Modifier
) {
    val title = Markdown.plainTitle(change.itemTitle)
    val keep = SwipeChoice(stringResource(R.string.review_keep)) {
        send(ReviewActionsEvent.Accept(change.id, change.itemTitle))
    }
    val revert = SwipeChoice(stringResource(R.string.review_revert)) {
        send(ReviewActionsEvent.Revert(change.id, change.itemTitle))
    }
    SwipeRow(start = keep, end = revert, modifier = modifier) {
        ChangeRow(change, onClick = onOpen, trailing = {
            RowChoice(keep, stringResource(R.string.review_keep_item, title))
            RowChoice(revert, stringResource(R.string.review_revert_item, title))
        })
    }
}

/** A choice as a quiet button on the row; [named] says which item it is for. */
@Composable
private fun RowChoice(choice: SwipeChoice, named: String) {
    AppButton(
        choice.label,
        choice.run,
        Modifier.semantics { contentDescription = named },
        style = ButtonStyle.QUIET
    )
}

@Composable
private fun ReviewToast(notice: ReviewNotice?, onEvent: (ReviewActionsEvent) -> Unit, modifier: Modifier = Modifier) {
    val text = when (notice) {
        null -> ""
        is ReviewNotice.Accepted ->
            reviewed(R.string.review_notice_accepted, R.string.review_notice_kept_item, notice.title)
        is ReviewNotice.Reverted ->
            reviewed(R.string.review_notice_reverted, R.string.review_notice_undone_item, notice.title)
        is ReviewNotice.AllAccepted -> stringResource(R.string.review_notice_all_accepted)
        is ReviewNotice.Failed -> notice.error.message()
        is ReviewNotice.Busy -> stringResource(R.string.error_catalog_busy)
        is ReviewNotice.Unavailable ->
            stringResource(if (notice.offline) R.string.error_needs_connection else R.string.error_view_only_key)
    }
    // Undo puts the changes back: a kept one waits here again, a reverted one is applied again.
    val putBack = when (notice) {
        is ReviewNotice.Accepted -> notice.changeIds
        is ReviewNotice.Reverted -> notice.changeIds
        else -> emptyList()
    }
    val restore = ReviewActionsEvent.Restore(putBack, kept = notice is ReviewNotice.Accepted)
    val undo: (() -> Unit)? = if (putBack.isEmpty()) null else ({ onEvent(restore) })
    ToastHost(
        message = notice?.let { ToastMessage(it.id, text, undo = undo) },
        onDismiss = { id -> onEvent(ReviewActionsEvent.DismissNotice(id)) },
        modifier = modifier
    )
}

/** "Kept: Pay rent" when the change names its item, else the bare word. */
@Composable
private fun reviewed(bare: Int, named: Int, title: String): String {
    val plain = Markdown.plainTitle(title)
    return if (plain.isBlank()) stringResource(bare) else stringResource(named, plain)
}
