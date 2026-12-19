package app.notesmcp.android.ui.feature.queue

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.outbox.ActionKind
import app.notesmcp.android.domain.outbox.ActionState
import app.notesmcp.android.domain.outbox.CheckOutcome
import app.notesmcp.android.domain.outbox.OutboxAction
import app.notesmcp.android.domain.outbox.Problem
import app.notesmcp.android.domain.outbox.WaitReason
import app.notesmcp.android.ui.common.PageHeader
import app.notesmcp.android.ui.common.message
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.Banner
import app.notesmcp.android.ui.designsystem.components.BannerTone
import app.notesmcp.android.ui.designsystem.components.ButtonStyle
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.components.Panel
import app.notesmcp.android.ui.designsystem.components.PendingBadge
import app.notesmcp.android.ui.designsystem.components.ToastHost
import app.notesmcp.android.ui.designsystem.components.ToastMessage
import app.notesmcp.android.ui.designsystem.components.listBottomPadding
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

@Composable
fun QueueRoute(viewModel: QueueViewModel, onBack: () -> Unit, modifier: Modifier = Modifier) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    QueueScreen(state, viewModel::onEvent, onBack, modifier)
}

@Composable
fun QueueScreen(state: QueueUiState, onEvent: (QueueEvent) -> Unit, onBack: () -> Unit, modifier: Modifier = Modifier) {
    Box(modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Column(Modifier.widthIn(max = Sizes.contentMaxWidth).fillMaxSize()) {
            PageHeader(stringResource(R.string.queue_title), onBack = onBack)
            CheckMessage(state, onEvent)
            if (state.actions.isEmpty()) {
                EmptyState(stringResource(R.string.queue_empty), Modifier.padding(Spacing.lg))
            } else {
                ActionList(state, onEvent)
            }
        }
        QueueToast(state, onEvent, Modifier.align(Alignment.BottomCenter))
    }
}

@Composable
private fun ActionList(state: QueueUiState, onEvent: (QueueEvent) -> Unit) {
    LazyColumn(
        Modifier.fillMaxSize(),
        contentPadding = androidx.compose.foundation.layout.PaddingValues(
            start = Spacing.lg,
            top = Spacing.lg,
            end = Spacing.lg,
            bottom = listBottomPadding()
        ),
        verticalArrangement = Arrangement.spacedBy(Spacing.md)
    ) {
        items(state.actions.size, key = { state.actions[it].id }, contentType = { "action" }) { index ->
            ActionCard(state.actions[index], onEvent)
        }
    }
}

/**
 * "Discarded: Buy milk" with Undo (the change is dropped only when the Undo window ends), else what Retry or Save
 * just did. A discard wins: its Undo is the one that matters.
 */
@Composable
internal fun QueueToast(state: QueueUiState, onEvent: (QueueEvent) -> Unit, modifier: Modifier = Modifier) {
    val discarded = state.discarded
    val notice = state.notice
    val message = when {
        discarded != null -> ToastMessage(
            discarded.id,
            stringResource(R.string.queue_discarded, discarded.title),
            undo = { onEvent(QueueEvent.UndoDiscard(discarded.id)) }
        )
        // Negative ids keep a notice from sharing an id with a discarded action.
        notice != null -> ToastMessage(-notice.id, stringResource(notice.words(), notice.title))
        else -> null
    }
    ToastHost(
        message = message,
        onDismiss = {
            if (discarded !=
                null
            ) {
                onEvent(QueueEvent.DismissDiscarded)
            } else {
                notice?.let { onEvent(QueueEvent.NoticeShown(it.id)) }
            }
        },
        modifier = modifier
    )
}

private fun QueueNotice.words(): Int = when (kind) {
    QueueNotice.Kind.RETRYING -> R.string.queue_retrying
    QueueNotice.Kind.RENAMED -> R.string.queue_renamed
}

@Composable
private fun CheckMessage(state: QueueUiState, onEvent: (QueueEvent) -> Unit) {
    val text = when {
        state.checkOutcome == CheckOutcome.FOUND_ON_SERVER -> stringResource(R.string.queue_check_found)
        state.checkOutcome == CheckOutcome.NOT_FOUND -> stringResource(R.string.queue_check_not_found)
        state.checkError != null -> state.checkError.message()
        else -> return
    }
    Banner(
        message = text,
        modifier = Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        tone = if (state.checkError != null) BannerTone.ERROR else BannerTone.INFO,
        actionLabel = stringResource(R.string.action_ok),
        onAction = { onEvent(QueueEvent.DismissMessage) }
    )
}

@Composable
private fun ActionCard(action: OutboxAction, onEvent: (QueueEvent) -> Unit) {
    Panel(Modifier.fillMaxWidth()) {
        Column(verticalArrangement = Arrangement.spacedBy(Spacing.sm)) {
            Row(
                horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
                verticalAlignment = Alignment.CenterVertically
            ) {
                AppText(action.title, modifier = Modifier.weight(1f), style = AppTheme.type.bodyStrong)
                PendingBadge(label = stringResource(action.label()))
            }
            AppText(stateText(action), style = AppTheme.type.secondary, color = AppTheme.colors.ink2)
            Buttons(action, onEvent)
        }
    }
}

@Composable
private fun stateText(action: OutboxAction): String = when (val problem = action.problem) {
    null -> stringResource(waitingText(action))
    is Problem.Scope -> stringResource(R.string.queue_problem_scope, problem.needed)
    is Problem.Refused -> stringResource(R.string.queue_problem_refused, problem.message)
    Problem.ProjectGone -> stringResource(R.string.queue_problem_project_gone)
    Problem.NotFound -> stringResource(R.string.queue_problem_not_found)
    is Problem.Conflict -> stringResource(R.string.queue_problem_conflict)
    Problem.ChangedElsewhere -> stringResource(R.string.queue_problem_changed_elsewhere)
    is Problem.Invalid -> stringResource(R.string.queue_problem_invalid, problem.field ?: "", problem.reason)
    Problem.MaybeExists -> stringResource(R.string.queue_problem_maybe_exists)
    Problem.ReadOnly -> stringResource(R.string.queue_problem_read_only)
    is Problem.ServerFailed -> stringResource(R.string.queue_problem_server, problem.status)
    is Problem.Blocked -> pluralStringResource(
        R.plurals.queue_problem_blocked,
        problem.blockerCount,
        problem.blockerCount
    )
    is Problem.Unexpected -> stringResource(R.string.queue_problem_unexpected, problem.detail)
}

/** What a pending action is waiting for: sending now, or why the last try did not go through. */
private fun waitingText(action: OutboxAction): Int = when {
    action.state == ActionState.SENDING -> R.string.queue_sending
    else -> when (action.waiting) {
        null, WaitReason.OFFLINE -> R.string.queue_waiting
        WaitReason.SERVER_SLOW -> R.string.queue_waiting_slow
        WaitReason.SERVER_BUSY -> R.string.queue_waiting_busy
        WaitReason.SERVER_UNAVAILABLE -> R.string.queue_waiting_unavailable
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Buttons(action: OutboxAction, onEvent: (QueueEvent) -> Unit) {
    // Wraps rather than clipping Discard off the card at large font sizes.
    FlowRow(
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalArrangement = Arrangement.spacedBy(Spacing.sm)
    ) {
        when (action.problem) {
            Problem.MaybeExists -> {
                AppButton(stringResource(R.string.queue_check), { onEvent(QueueEvent.Check(action.id)) })
                AppButton(stringResource(R.string.queue_send_anyway), { onEvent(QueueEvent.SendAnyway(action.id)) })
            }
            Problem.ProjectGone ->
                AppButton(stringResource(R.string.queue_without_project), {
                    onEvent(QueueEvent.CreateWithoutProject(action.id))
                })
            is Problem.Blocked ->
                AppButton(stringResource(R.string.force_complete_confirm), {
                    onEvent(QueueEvent.CompleteAnyway(action.id))
                })
            Problem.ChangedElsewhere ->
                AppButton(stringResource(R.string.queue_apply_anyway), { onEvent(QueueEvent.ApplyAnyway(action.id)) })
            null, is Problem.Scope, is Problem.Refused, Problem.NotFound, is Problem.Conflict,
            is Problem.ServerFailed, is Problem.Unexpected ->
                AppButton(stringResource(R.string.banner_action_retry), { onEvent(QueueEvent.Retry(action.id)) })
            is Problem.Invalid, Problem.ReadOnly -> Unit
        }
        AppButton(stringResource(R.string.queue_discard), {
            onEvent(QueueEvent.Discard(action.id))
        }, style = ButtonStyle.DANGER)
    }
}

private fun app.notesmcp.android.domain.outbox.OutboxAction.label(): Int = when (change?.kind) {
    app.notesmcp.android.domain.outbox.ChangeKind.COMPLETE -> R.string.queue_change_complete
    app.notesmcp.android.domain.outbox.ChangeKind.REOPEN -> R.string.queue_change_reopen
    app.notesmcp.android.domain.outbox.ChangeKind.SNOOZE -> R.string.queue_change_snooze
    app.notesmcp.android.domain.outbox.ChangeKind.UNSNOOZE -> R.string.queue_change_unsnooze
    app.notesmcp.android.domain.outbox.ChangeKind.SET_DUE, app.notesmcp.android.domain.outbox.ChangeKind.CLEAR_DUE ->
        R.string.queue_change_due
    null -> kind.label()
}

private fun ActionKind.label(): Int = when (this) {
    ActionKind.ITEM -> R.string.queue_kind_item
    ActionKind.PROJECT -> R.string.queue_kind_project
    ActionKind.TAG -> R.string.queue_kind_tag
    ActionKind.CHANGE -> R.string.queue_kind_change
    ActionKind.MESSAGE -> R.string.queue_kind_message
}
