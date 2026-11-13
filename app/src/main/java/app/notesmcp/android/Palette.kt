package app.notesmcp.android

/** Placeholder colour tokens (ARGB) until the design system lands; mirrors the web app's paper/ink. */
data class Palette(val background: Long, val ink: Long)

val LightPalette = Palette(background = 0xFFF4F3EF, ink = 0xFF12100E)
val DarkPalette = Palette(background = 0xFF141311, ink = 0xFFE5E0D4)

fun paletteFor(isDark: Boolean): Palette = if (isDark) DarkPalette else LightPalette
