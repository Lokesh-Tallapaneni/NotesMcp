package app.notesmcp.android.ui.designsystem.tokens

import androidx.compose.ui.graphics.Color

/** Every colour role of the design system, for one theme. Values come from the web app's ds.css. */
data class AppColors(
    val bg: Color,
    val surface: Color,
    val sidebar: Color,
    val selected: Color,
    val ink: Color,
    val ink2: Color,
    val ink3: Color,
    val line: Color,
    val lineCtl: Color,
    val lineStrong: Color,
    val signal: Color,
    val signalSoft: Color,
    val wait: Color,
    val waitSoft: Color,
    val positive: Color,
    val agent: Color,
    val agentBg: Color,
    val onInk: Color,
    val scrim: Color,
    val isDark: Boolean,
) {
    /** Row and nav hover fill: the selected tint at about half strength. */
    val hover: Color get() = selected.copy(alpha = HOVER_ALPHA)

    private companion object {
        const val HOVER_ALPHA = 0.55f
    }
}

val LightColors = AppColors(
    bg = Color(0xFFF4F3EF),
    surface = Color(0xFFFBFAF8),
    sidebar = Color(0xFFEEEDE8),
    selected = Color(0xFFE1DED6),
    ink = Color(0xFF16140F),
    ink2 = Color(0xFF56524A),
    ink3 = Color(0xFF625E55),
    line = Color(0xFFDCD9D0),
    lineCtl = Color(0xFF8C877E),
    lineStrong = Color(0xFF8F8A80),
    signal = Color(0xFFA62B22),
    signalSoft = Color(0xFFF8E3E0),
    wait = Color(0xFF7D540A),
    waitSoft = Color(0xFFF6ECD5),
    positive = Color(0xFF356A40),
    agent = Color(0xFF3C5A80),
    agentBg = Color(0xFFE4EAF3),
    onInk = Color(0xFFFBFAF8),
    scrim = Color(0x7316140F),
    isDark = false,
)

val DarkColors = AppColors(
    bg = Color(0xFF141311),
    surface = Color(0xFF1B1A17),
    sidebar = Color(0xFF181714),
    selected = Color(0xFF2A2823),
    ink = Color(0xFFECE8DF),
    ink2 = Color(0xFFB8B2A5),
    ink3 = Color(0xFFA39D90),
    line = Color(0xFF2F2D28),
    lineCtl = Color(0xFF6D685D),
    lineStrong = Color(0xFF7A7569),
    signal = Color(0xFFF26B5D),
    signalSoft = Color(0xFF3A2220),
    wait = Color(0xFFD6A447),
    waitSoft = Color(0xFF39301F),
    positive = Color(0xFF7FB08A),
    agent = Color(0xFF8DA8CE),
    agentBg = Color(0xFF232B38),
    onInk = Color(0xFF141311),
    scrim = Color(0x99000000),
    isDark = true,
)
