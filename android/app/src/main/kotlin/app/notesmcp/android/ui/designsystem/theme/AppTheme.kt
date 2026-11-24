package app.notesmcp.android.ui.designsystem.theme

import android.provider.Settings
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.text.selection.LocalTextSelectionColors
import androidx.compose.foundation.text.selection.TextSelectionColors
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.ReadOnlyComposable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import app.notesmcp.android.ui.designsystem.tokens.AppColors
import app.notesmcp.android.ui.designsystem.tokens.AppTypography
import app.notesmcp.android.ui.designsystem.tokens.DarkColors
import app.notesmcp.android.ui.designsystem.tokens.LightColors

private val LocalColors = staticCompositionLocalOf { LightColors }
private val LocalTypography = staticCompositionLocalOf { AppTypography() }
private val LocalReduceMotion = compositionLocalOf { false }

/** Access to the design tokens from any composable. */
object AppTheme {
    val colors: AppColors
        @Composable @ReadOnlyComposable
        get() = LocalColors.current
    val type: AppTypography
        @Composable @ReadOnlyComposable
        get() = LocalTypography.current

    /** True when the system "remove animations" setting is on. */
    val reduceMotion: Boolean
        @Composable @ReadOnlyComposable
        get() = LocalReduceMotion.current
}

/** Whether the user turned animations off in system settings (animator duration scale of 0). */
@Composable
fun rememberSystemReduceMotion(): Boolean {
    val resolver = LocalContext.current.contentResolver
    return remember(resolver) {
        Settings.Global.getFloat(resolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f) == 0f
    }
}

/** Applies the colour, type and motion tokens. [dark] and [reduceMotion] are overridable for previews and tests. */
@Composable
fun AppTheme(
    dark: Boolean = isSystemInDarkTheme(),
    reduceMotion: Boolean = rememberSystemReduceMotion(),
    content: @Composable () -> Unit
) {
    val colors = if (dark) DarkColors else LightColors
    val selection =
        TextSelectionColors(handleColor = colors.ink, backgroundColor = colors.ink.copy(alpha = SELECTION_ALPHA))
    CompositionLocalProvider(
        LocalColors provides colors,
        LocalTypography provides AppTypography(),
        LocalReduceMotion provides reduceMotion,
        LocalTextSelectionColors provides selection,
        content = content
    )
}

private const val SELECTION_ALPHA = 0.2f

/** A colour with an alpha, for tints. */
fun Color.tint(alpha: Float): Color = copy(alpha = alpha)
