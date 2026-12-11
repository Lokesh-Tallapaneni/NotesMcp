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
import app.notesmcp.android.core.settings.Palette
import app.notesmcp.android.ui.designsystem.tokens.AppColors
import app.notesmcp.android.ui.designsystem.tokens.AppTypography
import app.notesmcp.android.ui.designsystem.tokens.Faces
import app.notesmcp.android.ui.designsystem.tokens.GraphiteLight
import app.notesmcp.android.ui.designsystem.tokens.LocalRadii
import app.notesmcp.android.ui.designsystem.tokens.RadiusSet
import app.notesmcp.android.ui.designsystem.tokens.colorsFor
import app.notesmcp.android.ui.designsystem.tokens.withWallpaperAccent

private val LocalColors = staticCompositionLocalOf { GraphiteLight }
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

/**
 * Applies the colour, type, corner and motion tokens of [palette]. [dark] and [reduceMotion] are overridable for
 * previews and tests.
 */
@Composable
fun AppTheme(
    palette: Palette = Palette.DEFAULT,
    dark: Boolean = isSystemInDarkTheme(),
    reduceMotion: Boolean = rememberSystemReduceMotion(),
    wallpaperColors: Boolean = false,
    blackWhenDark: Boolean = false,
    content: @Composable () -> Unit
) {
    val base = colorsFor(palette, dark, blackWhenDark)
    val context = LocalContext.current
    val accent = if (wallpaperColors) systemAccent(context, dark) else null
    val colors = if (accent != null) base.withWallpaperAccent(accent) else base
    val selection =
        TextSelectionColors(handleColor = colors.ink, backgroundColor = colors.ink.copy(alpha = SELECTION_ALPHA))
    CompositionLocalProvider(
        LocalColors provides colors,
        LocalTypography provides AppTypography(Faces.forPalette(palette)),
        LocalRadii provides RadiusSet.forPalette(palette),
        LocalReduceMotion provides reduceMotion,
        LocalTextSelectionColors provides selection,
        content = content
    )
}

private const val SELECTION_ALPHA = 0.2f

/** The phone's wallpaper accent (Android 12 and later), darker for the light theme and lighter for the dark one. */
private fun systemAccent(context: android.content.Context, dark: Boolean): Color? {
    if (android.os.Build.VERSION.SDK_INT < android.os.Build.VERSION_CODES.S) return null
    val id = if (dark) android.R.color.system_accent1_200 else android.R.color.system_accent1_700
    return Color(context.getColor(id))
}

/** A colour with an alpha, for tints. */
fun Color.tint(alpha: Float): Color = copy(alpha = alpha)
