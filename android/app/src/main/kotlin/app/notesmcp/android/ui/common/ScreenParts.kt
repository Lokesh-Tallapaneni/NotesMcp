package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.domain.format.RecordSentences
import app.notesmcp.android.domain.freshness.Freshness
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.EmptyState
import app.notesmcp.android.ui.designsystem.components.LocalRefresh
import app.notesmcp.android.ui.designsystem.components.Skeleton
import app.notesmcp.android.ui.designsystem.components.TouchTarget
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** What a refresh is doing right now, shared by the list screens' view models. */
data class RefreshState(val refreshing: Boolean = false, val error: AppError? = null)

private val BANNER_ERRORS = setOf(AppError.Offline, AppError.ServerNotAnswering, AppError.Unauthorized)

/**
 * The error to show as an inline notice on a screen that still has saved data. Offline, server trouble and a
 * rejected key already have the banner at the top of the app, so they are not repeated.
 */
fun AppError.inlineNoticeOrNull(): AppError? = takeUnless {
    it is AppError.ServerTrouble || it in BANNER_ERRORS
}

/** Plain-words text for an error, from strings.xml (never a raw exception message). */
@Composable
fun AppError.message(): String = when (this) {
    AppError.Offline -> stringResource(R.string.error_offline_no_data)
    AppError.ServerNotAnswering -> stringResource(R.string.error_server_not_answering)
    is AppError.ServerTrouble -> message.ifBlank { stringResource(R.string.error_server) }
    AppError.Unauthorized -> stringResource(R.string.error_unauthorized)
    is AppError.Forbidden -> stringResource(R.string.error_forbidden, neededScope)
    is AppError.RateLimited -> stringResource(R.string.error_rate_limited, retryAfterSeconds.toInt())
    is AppError.BadResponse -> stringResource(R.string.error_bad_response)
    is AppError.TooLarge -> stringResource(R.string.error_too_large, (limitBytes / BYTES_PER_MIB).toInt())
    is AppError.Conflict -> stringResource(R.string.error_conflict)
    is AppError.Blocked -> pluralStringResource(R.plurals.error_blocked, blockerCount, blockerCount)
    AppError.Cycle -> stringResource(R.string.error_cycle)
    AppError.AlreadyReviewed -> stringResource(R.string.error_already_reviewed)
    AppError.ReadOnlyItem -> stringResource(R.string.error_read_only_item)
    is AppError.SyncFailed -> when (outcome) {
        "not_configured" -> stringResource(R.string.error_sync_not_configured)
        "skipped_ratelimit" -> stringResource(R.string.error_sync_rate_limited)
        else -> stringResource(R.string.error_sync_failed, reason ?: outcome)
    }
    AppError.NotFound -> stringResource(R.string.error_not_found)
    AppError.RouteMissing -> stringResource(R.string.error_route_missing)
    is AppError.Refused -> message.ifBlank { stringResource(R.string.error_refused) }
    is AppError.Validation -> when {
        reason.isBlank() -> stringResource(R.string.error_validation)
        // A fragment names the field ("title", "tags"), so the person knows which input to change.
        namesField -> stringResource(R.string.error_validation_field, field.orEmpty(), reason)
        else -> reason
    }
    is AppError.RecordRejected -> errors.joinToString(" ") { RecordSentences.say(it) }
    is AppError.NotAllowed -> stringResource(
        when (reason) {
            AppError.NotAllowed.Reason.OFFLINE -> R.string.error_needs_connection
            AppError.NotAllowed.Reason.READ_ONLY_KEY -> R.string.error_view_only_key
            AppError.NotAllowed.Reason.ADMIN_REQUIRED -> R.string.error_admin_only
            AppError.NotAllowed.Reason.PENDING_ITEM -> R.string.error_pending_item
        }
    )
    is AppError.Unknown -> stringResource(R.string.error_unknown)
}

/** A screen that could not load at all: the reason, and Try again when trying again can help. */
@Composable
fun ErrorState(error: AppError, onRetry: () -> Unit, modifier: Modifier = Modifier) {
    val retry = retryCanHelp(error)
    EmptyState(
        title = stringResource(R.string.error_load_title),
        body = error.message(),
        actionLabel = if (retry) stringResource(R.string.action_try_again) else null,
        onAction = if (retry) onRetry else null,
        modifier = modifier
    )
}

/** A key's own limits do not change by asking again; everything else (network, server, rate limit) may. */
internal fun retryCanHelp(error: AppError): Boolean = when (error) {
    is AppError.Forbidden, AppError.Unauthorized -> false
    is AppError.NotAllowed -> error.reason == AppError.NotAllowed.Reason.OFFLINE
    else -> true
}

/** Grey rows standing in for a list while it loads. Announced as one "Loading" region. */
@Composable
fun LoadingRows(modifier: Modifier = Modifier, rows: Int = LOADING_ROWS) {
    val description = stringResource(R.string.a11y_loading)
    Column(
        modifier
            .fillMaxWidth()
            .padding(horizontal = Spacing.lg)
            .semantics { contentDescription = description },
        verticalArrangement = Arrangement.spacedBy(Spacing.lg)
    ) {
        repeat(rows) {
            Row(
                horizontalArrangement = Arrangement.spacedBy(Spacing.md),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Skeleton(Modifier.width(SKELETON_ICON), height = SKELETON_ICON)
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
                    Skeleton(height = SKELETON_TITLE)
                    Skeleton(height = SKELETON_META)
                }
            }
        }
    }
}

/** "Updated 3 min ago", with the stronger note when the data is a day old or more. */
@Composable
fun FreshnessFooter(freshness: Freshness, modifier: Modifier = Modifier) {
    val text = when (freshness) {
        Freshness.Never -> stringResource(R.string.updated_never)
        Freshness.JustNow -> stringResource(R.string.updated_just_now)
        is Freshness.MinutesAgo -> stringResource(R.string.updated_minutes_ago, freshness.minutes)
        is Freshness.HoursAgo -> stringResource(R.string.updated_hours_ago, freshness.hours)
        is Freshness.DaysAgo -> stringResource(R.string.updated_days_ago, freshness.days)
    }
    val refresh = LocalRefresh.current
    if (refresh == null) {
        AppText(
            text,
            modifier = modifier.fillMaxWidth().padding(Spacing.lg),
            style = AppTheme.type.caption,
            color = AppTheme.colors.ink3
        )
        return
    }
    // The pull is the gesture; this is the same refresh as a button, for TalkBack, a keyboard or switch access.
    TouchTarget(onClick = refresh, modifier = modifier.fillMaxWidth()) {
        Row(
            Modifier.fillMaxWidth().padding(horizontal = Spacing.lg),
            horizontalArrangement = Arrangement.spacedBy(Spacing.xs)
        ) {
            AppText(text, style = AppTheme.type.caption, color = AppTheme.colors.ink3)
            AppText("·", style = AppTheme.type.caption, color = AppTheme.colors.ink3)
            AppText(
                stringResource(R.string.action_refresh),
                style = AppTheme.type.caption,
                color = AppTheme.colors.accent
            )
        }
    }
}

/** "5 items" heading counts with the right plural. */
@Composable
fun itemCountText(count: Int): String = pluralStringResource(R.plurals.today_act_count, count, count)

private const val LOADING_ROWS = 6
private val SKELETON_ICON = Spacing.xl - Spacing.xs
private val SKELETON_TITLE = Spacing.lg
private val SKELETON_META = Spacing.md

private const val BYTES_PER_MIB = 1024 * 1024
