package app.notesmcp.android.ui.designsystem.tokens

import androidx.compose.ui.graphics.Color
import app.notesmcp.android.core.settings.Palette

/**
 * Every colour role of the design system, for one palette and mode. The values are the web's (ds.css), and
 * tests/web/test_android_palettes_match_web.py in the server repo fails when the two differ.
 */
data class AppColors(
    val bg: Color,
    val surface: Color,
    val sidebar: Color,
    val selected: Color,
    val hover: Color,
    val ink: Color,
    val ink2: Color,
    val ink3: Color,
    val line: Color,
    val lineCtl: Color,
    val lineStrong: Color,
    /** The palette's one accent: primary buttons, links, mentions, the tab underline, focus. */
    val accent: Color,
    val accentHover: Color,
    val accentSoft: Color,
    val onAccent: Color,
    val signal: Color,
    val signalSoft: Color,
    val wait: Color,
    val waitSoft: Color,
    val positive: Color,
    val agent: Color,
    val agentBg: Color,
    val onInk: Color,
    val scrim: Color,
    val isDark: Boolean
)

/** Agent chip colours (text, soft background), the same values as ds.css --agent-1..6; each passes WCAG AA. */
private val AGENT_CHIPS_LIGHT = listOf(
    Color(0xFF0F6E66) to Color(0xFFE0F2F0),
    Color(0xFF6B46C1) to Color(0xFFEFE9FB),
    Color(0xFF9A4A12) to Color(0xFFFBEADF),
    Color(0xFFB0285F) to Color(0xFFFBE7EF),
    Color(0xFF56650F) to Color(0xFFEEF2D8),
    Color(0xFF3949AB) to Color(0xFFE8EAF8)
)
private val AGENT_CHIPS_DARK = listOf(
    Color(0xFF6FD0C5) to Color(0xFF15302D),
    Color(0xFFB9A2F0) to Color(0xFF2A2240),
    Color(0xFFF0A36B) to Color(0xFF3A2618),
    Color(0xFFF08FB5) to Color(0xFF3A1D2A),
    Color(0xFFC3D36B) to Color(0xFF2B2F14),
    Color(0xFF9AA7F0) to Color(0xFF1F2440)
)

/** Text and background of agent chip colour [n] (1..6, from chipColours). */
fun AppColors.agentChip(n: Int): Pair<Color, Color> =
    (if (isDark) AGENT_CHIPS_DARK else AGENT_CHIPS_LIGHT)[(n - 1).mod(AGENT_CHIPS_LIGHT.size)]

fun colorsFor(palette: Palette, dark: Boolean, black: Boolean = false): AppColors {
    val colors = when (palette) {
        Palette.GRAPHITE -> if (dark) GraphiteDark else GraphiteLight
        Palette.PAPER -> if (dark) PaperDark else PaperLight
        Palette.CONSOLE -> if (dark) ConsoleDark else ConsoleLight
    }
    return if (dark && black) colors.onBlack() else colors
}

/**
 * Black for OLED screens: the page and sidebar go near-black (grey 5 of 255, which reads as black but stops the
 * smearing pure black shows on OLED when text scrolls), and panels take the palette's dark page so they stand off.
 */
private fun AppColors.onBlack(): AppColors = copy(bg = NEAR_BLACK, sidebar = NEAR_BLACK, surface = bg)

private val NEAR_BLACK = Color(0xFF050505)

val GraphiteLight = AppColors(
    bg = Color(0xFFFAFAFA),
    surface = Color(0xFFFFFFFF),
    sidebar = Color(0xFFF4F4F5),
    selected = Color(0xFFD6D6DA),
    hover = Color(0xFFD0D0D5),
    ink = Color(0xFF171717),
    ink2 = Color(0xFF525252),
    ink3 = Color(0xFF59595E),
    line = Color(0xFFE4E4E7),
    lineCtl = Color(0xFF8B8B92),
    lineStrong = Color(0xFFA1A1A8),
    accent = Color(0xFF2F5BD3),
    accentHover = Color(0xFF2850BD),
    accentSoft = Color(0xFFE8EEFB),
    onAccent = Color(0xFFFFFFFF),
    signal = Color(0xFFC0362C),
    signalSoft = Color(0xFFFDECEA),
    wait = Color(0xFF8A5A00),
    waitSoft = Color(0xFFFBF1DC),
    positive = Color(0xFF2C7A45),
    agent = Color(0xFF3D6B73),
    agentBg = Color(0xFFE3EFF1),
    onInk = Color(0xFFFFFFFF),
    scrim = Color(0x730A0A0C),
    isDark = false
)

val GraphiteDark = AppColors(
    bg = Color(0xFF141415),
    surface = Color(0xFF19191B),
    sidebar = Color(0xFF0F0F10),
    selected = Color(0xFF2F2F34),
    hover = Color(0xFF353539),
    ink = Color(0xFFEDEDED),
    ink2 = Color(0xFFA4A4A8),
    ink3 = Color(0xFF9D9DA4),
    line = Color(0xFF2A2A2D),
    lineCtl = Color(0xFF66666E),
    lineStrong = Color(0xFF55555C),
    accent = Color(0xFF7A9CF0),
    accentHover = Color(0xFF92AFF5),
    accentSoft = Color(0xFF1E2640),
    onAccent = Color(0xFF0B0D14),
    signal = Color(0xFFF0736A),
    signalSoft = Color(0xFF3A1F1D),
    wait = Color(0xFFE0B25A),
    waitSoft = Color(0xFF3A2F15),
    positive = Color(0xFF5CC28A),
    agent = Color(0xFF7FB5BD),
    agentBg = Color(0xFF1D2D30),
    onInk = Color(0xFF141415),
    scrim = Color(0x99000000),
    isDark = true
)

val PaperLight = AppColors(
    bg = Color(0xFFF4F3EF),
    surface = Color(0xFFFBFAF8),
    sidebar = Color(0xFFEEEDE8),
    selected = Color(0xFFD3D0C9),
    hover = Color(0xFFCECAC1),
    ink = Color(0xFF16140F),
    ink2 = Color(0xFF56524A),
    ink3 = Color(0xFF59554D),
    line = Color(0xFFDCD9D0),
    lineCtl = Color(0xFF8C877E),
    lineStrong = Color(0xFF8F8A80),
    accent = Color(0xFF16140F),
    accentHover = Color(0xFF312F2A),
    accentSoft = Color(0xFFE1DED6),
    onAccent = Color(0xFFFBFAF8),
    signal = Color(0xFFA62B22),
    signalSoft = Color(0xFFF8E3E0),
    wait = Color(0xFF7D540A),
    waitSoft = Color(0xFFF6ECD5),
    positive = Color(0xFF356A40),
    agent = Color(0xFF3C5A80),
    agentBg = Color(0xFFE4EAF3),
    onInk = Color(0xFFFBFAF8),
    scrim = Color(0x8C0C0B09),
    isDark = false
)

val PaperDark = AppColors(
    bg = Color(0xFF141311),
    surface = Color(0xFF1B1A17),
    sidebar = Color(0xFF181714),
    selected = Color(0xFF32302B),
    hover = Color(0xFF37342E),
    ink = Color(0xFFECE8DF),
    ink2 = Color(0xFFB8B2A5),
    ink3 = Color(0xFFA39D90),
    line = Color(0xFF2F2D28),
    lineCtl = Color(0xFF6D685D),
    lineStrong = Color(0xFF7A7569),
    accent = Color(0xFFECE8DF),
    accentHover = Color(0xFFD2CEC6),
    accentSoft = Color(0xFF2A2823),
    onAccent = Color(0xFF141311),
    signal = Color(0xFFF26B5D),
    signalSoft = Color(0xFF3A2220),
    wait = Color(0xFFD6A447),
    waitSoft = Color(0xFF3A2F14),
    positive = Color(0xFF7FB08A),
    agent = Color(0xFF8DA8CE),
    agentBg = Color(0xFF232B38),
    onInk = Color(0xFF141311),
    scrim = Color(0x99000000),
    isDark = true
)

val ConsoleLight = AppColors(
    bg = Color(0xFFF6F3EC),
    surface = Color(0xFFFBF9F2),
    sidebar = Color(0xFFF2EEE5),
    selected = Color(0xFFD6D1C4),
    hover = Color(0xFFD1CBBD),
    ink = Color(0xFF12100E),
    ink2 = Color(0xFF4F4B43),
    ink3 = Color(0xFF5A564B),
    line = Color(0xFFDDD8CB),
    lineCtl = Color(0xFF8A8475),
    lineStrong = Color(0xFFA89B7E),
    accent = Color(0xFFB8324A),
    accentHover = Color(0xFF9E2A3F),
    accentSoft = Color(0xFFF6E4E6),
    onAccent = Color(0xFFFFFFFF),
    signal = Color(0xFFA8261F),
    signalSoft = Color(0xFFF8E3E0),
    wait = Color(0xFF7A5A12),
    waitSoft = Color(0xFFF4ECD8),
    positive = Color(0xFF4A5D3A),
    agent = Color(0xFF3C5A80),
    agentBg = Color(0xFFE4EAF3),
    onInk = Color(0xFFFBF9F2),
    scrim = Color(0x8012100E),
    isDark = false
)

val ConsoleDark = AppColors(
    bg = Color(0xFF12100E),
    surface = Color(0xFF1A1814),
    sidebar = Color(0xFF0E0D0B),
    selected = Color(0xFF34302A),
    hover = Color(0xFF3B362F),
    ink = Color(0xFFE5E0D4),
    ink2 = Color(0xFFA8A498),
    ink3 = Color(0xFFA49F93),
    line = Color(0xFF322D26),
    lineCtl = Color(0xFF6B6559),
    lineStrong = Color(0xFF3A3328),
    accent = Color(0xFFE8677A),
    accentHover = Color(0xFFEE8493),
    accentSoft = Color(0xFF3A1E24),
    onAccent = Color(0xFF12100E),
    signal = Color(0xFFEB6355),
    signalSoft = Color(0xFF3A2220),
    wait = Color(0xFFD6A447),
    waitSoft = Color(0xFF3A2F14),
    positive = Color(0xFF87A96B),
    agent = Color(0xFF8DA8CE),
    agentBg = Color(0xFF232B38),
    onInk = Color(0xFF12100E),
    scrim = Color(0x99000000),
    isDark = true
)
