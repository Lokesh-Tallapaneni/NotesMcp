package app.notesmcp.android.ui.designsystem.tokens

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.compositeOver
import kotlin.math.pow

/** Text on the surface needs at least this contrast (WCAG AA for normal text). */
const val MIN_ACCENT_CONTRAST = 4.5f
private const val TINT_ALPHA = 0.14f
private const val LUMINANCE_OFFSET = 0.05f

private fun channel(value: Float): Float =
    if (value <= 0.03928f) value / 12.92f else ((value + 0.055f) / 1.055f).toDouble().pow(2.4).toFloat()

private fun luminance(color: Color): Float =
    0.2126f * channel(color.red) + 0.7152f * channel(color.green) + 0.0722f * channel(color.blue)

/** WCAG contrast ratio between two opaque colours, 1 to 21. */
fun contrastRatio(a: Color, b: Color): Float {
    val high = maxOf(luminance(a), luminance(b))
    val low = minOf(luminance(a), luminance(b))
    return (high + LUMINANCE_OFFSET) / (low + LUMINANCE_OFFSET)
}

/**
 * Takes the wallpaper's accent for the colours that are only decoration (the agent blue, its background tint and the
 * selected-row tint). Status colours (overdue red, waiting amber, done green) keep their meaning, and an accent that
 * would be hard to read on the surface is ignored, so the app is never less readable than with its own colours.
 */
fun AppColors.withWallpaperAccent(accent: Color): AppColors {
    if (contrastRatio(accent, surface) < MIN_ACCENT_CONTRAST) return this
    return copy(
        agent = accent,
        agentBg = accent.copy(alpha = TINT_ALPHA).compositeOver(surface),
        selected = accent.copy(alpha = TINT_ALPHA).compositeOver(bg)
    )
}
