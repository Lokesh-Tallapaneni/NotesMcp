package app.notesmcp.android.ui.designsystem.components

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

private const val SHIMMER_LOW = 0.45f
private val PROGRESS_HEIGHT = 6.dp

/** How serious a banner is; picks its accent colour. */
enum class BannerTone { INFO, WARNING, ERROR }

/** Inline notice at the top of a screen: offline, needs-attention, errors. Announced to screen readers. */
@Composable
fun Banner(
    message: String,
    modifier: Modifier = Modifier,
    tone: BannerTone = BannerTone.INFO,
    actionLabel: String? = null,
    onAction: (() -> Unit)? = null
) {
    val colors = AppTheme.colors
    val accent = when (tone) {
        BannerTone.INFO -> colors.ink3
        BannerTone.WARNING -> colors.wait
        BannerTone.ERROR -> colors.signal
    }
    Row(
        modifier = modifier
            .fillMaxWidth()
            .semantics { liveRegion = LiveRegionMode.Polite }
            .clip(Radii.control)
            .background(colors.surface)
            .border(Sizes.hairline, accent, Radii.control)
            .padding(horizontal = Spacing.md, vertical = Spacing.sm),
        horizontalArrangement = Arrangement.spacedBy(Spacing.md),
        verticalAlignment = Alignment.CenterVertically
    ) {
        AppText(message, modifier = Modifier.weight(1f), style = AppTheme.type.secondary)
        if (actionLabel != null && onAction != null) AppButton(actionLabel, onAction, style = ButtonStyle.QUIET)
    }
}

/**
 * A slim one-line status (offline, server trouble): a dot in the tone's colour and the words, about 28 dp tall,
 * so it says what is going on without pushing the page down like a [Banner]. Announced to screen readers.
 */
@Composable
fun StatusChip(message: String, modifier: Modifier = Modifier, tone: BannerTone = BannerTone.WARNING) {
    val colors = AppTheme.colors
    val accent = when (tone) {
        BannerTone.INFO -> colors.ink3
        BannerTone.WARNING -> colors.wait
        BannerTone.ERROR -> colors.signal
    }
    Row(
        modifier
            .semantics { liveRegion = LiveRegionMode.Polite }
            .heightIn(min = Sizes.statusChip)
            .clip(Radii.full)
            .background(colors.surface)
            .border(Sizes.hairline, colors.line, Radii.full)
            .padding(horizontal = Spacing.md),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Canvas(Modifier.size(STATUS_DOT)) { drawCircle(accent) }
        AppText(message, style = AppTheme.type.caption, color = colors.ink2, maxLines = 1)
    }
}

private val STATUS_DOT = 8.dp

/** Centered message for a screen with nothing to show, with one optional action. */
@Composable
fun EmptyState(
    title: String,
    modifier: Modifier = Modifier,
    body: String? = null,
    actionLabel: String? = null,
    onAction: (() -> Unit)? = null
) {
    Column(
        modifier = modifier.fillMaxWidth().padding(Spacing.xl),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(Spacing.sm)
    ) {
        AppText(title, style = AppTheme.type.sectionTitle, textAlign = TextAlign.Center)
        if (body !=
            null
        ) {
            AppText(
                body,
                style = AppTheme.type.secondary,
                color = AppTheme.colors.ink3,
                textAlign = TextAlign.Center
            )
        }
        if (actionLabel != null && onAction != null) {
            Box(Modifier.padding(top = Spacing.sm)) { AppButton(actionLabel, onAction, style = ButtonStyle.PRIMARY) }
        }
    }
}

/** Grey placeholder block that fades while content loads. Static when reduced motion is on. */
@Composable
fun Skeleton(modifier: Modifier = Modifier, height: Dp = 16.dp) {
    val alpha = if (AppTheme.reduceMotion) {
        SHIMMER_LOW
    } else {
        rememberInfiniteTransition(label = "shimmer").animateFloat(
            initialValue = SHIMMER_LOW,
            targetValue = 1f,
            animationSpec = infiniteRepeatable(tween(Motion.SHIMMER_LOOP), RepeatMode.Reverse),
            label = "shimmerAlpha"
        ).value
    }
    Box(
        modifier
            .fillMaxWidth()
            .height(height)
            .alpha(alpha)
            .clip(Radii.small)
            .background(AppTheme.colors.selected)
    )
}

/**
 * A small turning ring for work in progress. It keeps turning when animations are removed (a busy signal is
 * feedback, not decoration) but more slowly, and reads out as "Working".
 */
@Composable
fun Spinner(modifier: Modifier = Modifier, size: Dp = SPINNER_SIZE, color: Color = AppTheme.colors.ink) {
    val turn by rememberInfiniteTransition(label = "spinner").animateFloat(
        initialValue = 0f,
        targetValue = FULL_TURN,
        animationSpec = infiniteRepeatable(
            tween(if (AppTheme.reduceMotion) SPINNER_SLOW_MS else SPINNER_MS, easing = LinearEasing)
        ),
        label = "spinnerTurn"
    )
    val description = stringResource(R.string.a11y_working)
    Canvas(modifier.size(size).semantics { contentDescription = description }) {
        val stroke = Stroke(width = size.toPx() / SPINNER_STROKE_DIVISOR, cap = StrokeCap.Round)
        drawArc(color.copy(alpha = SPINNER_TRACK_ALPHA), 0f, FULL_TURN, false, style = stroke)
        drawArc(color, turn, SPINNER_ARC, false, style = stroke)
    }
}

private val SPINNER_SIZE = 18.dp
private const val SPINNER_MS = 900
private const val SPINNER_SLOW_MS = 1800
private const val FULL_TURN = 360f
private const val SPINNER_ARC = 100f
private const val SPINNER_STROKE_DIVISOR = 8f
private const val SPINNER_TRACK_ALPHA = 0.2f

/**
 * Thin progress bar. [fraction] null means the size is unknown: a short segment keeps sliding across, more slowly
 * when animations are removed (like [Spinner], it is a busy signal), so work in progress never reads as stuck at 0%.
 */
@Composable
fun ProgressBar(fraction: Float?, modifier: Modifier = Modifier, color: Color = AppTheme.colors.ink) {
    Box(modifier.fillMaxWidth().height(PROGRESS_HEIGHT).clip(Radii.small).background(AppTheme.colors.selected)) {
        if (fraction == null) {
            UnknownProgress(color)
        } else {
            Box(Modifier.fillMaxWidth(fraction.coerceIn(0f, 1f)).height(PROGRESS_HEIGHT).background(color))
        }
    }
}

@Composable
private fun BoxScope.UnknownProgress(color: Color) {
    val at by rememberInfiniteTransition(label = "progress").animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            tween(if (AppTheme.reduceMotion) PROGRESS_SLOW_MS else PROGRESS_MS, easing = LinearEasing)
        ),
        label = "progressAt"
    )
    Canvas(Modifier.matchParentSize()) {
        val segment = size.width * PROGRESS_SEGMENT
        drawRect(color, topLeft = Offset(at * (size.width + segment) - segment, 0f), size = Size(segment, size.height))
    }
}

private const val PROGRESS_MS = 1200
private const val PROGRESS_SLOW_MS = 2400
private const val PROGRESS_SEGMENT = 0.3f
