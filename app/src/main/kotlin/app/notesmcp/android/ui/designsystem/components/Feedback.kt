package app.notesmcp.android.ui.designsystem.components

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

private const val SHIMMER_MS = 1400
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
            animationSpec = infiniteRepeatable(tween(SHIMMER_MS), RepeatMode.Reverse),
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

/** Thin progress bar; [fraction] null means unknown and shows a full muted bar. */
@Composable
fun ProgressBar(fraction: Float?, modifier: Modifier = Modifier, color: Color = AppTheme.colors.ink) {
    Box(modifier.fillMaxWidth().height(PROGRESS_HEIGHT).clip(Radii.small).background(AppTheme.colors.selected)) {
        val shown = fraction?.coerceIn(0f, 1f) ?: 1f
        Box(
            Modifier
                .fillMaxWidth(shown)
                .height(PROGRESS_HEIGHT)
                .background(if (fraction == null) AppTheme.colors.lineStrong else color)
        )
    }
}
