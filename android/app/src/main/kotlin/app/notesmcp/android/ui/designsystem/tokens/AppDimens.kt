package app.notesmcp.android.ui.designsystem.tokens

import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.ReadOnlyComposable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import app.notesmcp.android.core.settings.Palette

/** Spacing on a 4 dp grid. */
object Spacing {
    val xxs = 2.dp
    val xs = 4.dp
    val sm = 8.dp
    val md = 12.dp
    val lg = 16.dp
    val xl = 24.dp
    val xxl = 32.dp
    val huge = 48.dp
    val screenMarginCompact = 16.dp
    val screenMarginWide = 24.dp
}

/** Corner radii; each palette has its own (Console is nearly square), read from the theme. */
data class RadiusSet(val small: Dp, val control: Dp, val panel: Dp, val sheet: Dp) {
    companion object {
        fun forPalette(palette: Palette): RadiusSet = when (palette) {
            Palette.GRAPHITE -> RadiusSet(small = 4.dp, control = 8.dp, panel = 12.dp, sheet = 16.dp)
            Palette.PAPER -> RadiusSet(small = 4.dp, control = 6.dp, panel = 10.dp, sheet = 16.dp)
            Palette.CONSOLE -> RadiusSet(small = 2.dp, control = 3.dp, panel = 4.dp, sheet = 6.dp)
        }
    }
}

val LocalRadii = staticCompositionLocalOf { RadiusSet.forPalette(Palette.DEFAULT) }

object Radii {
    val control: RoundedCornerShape
        @Composable @ReadOnlyComposable
        get() = RoundedCornerShape(LocalRadii.current.control)
    val panel: RoundedCornerShape
        @Composable @ReadOnlyComposable
        get() = RoundedCornerShape(LocalRadii.current.panel)
    val small: RoundedCornerShape
        @Composable @ReadOnlyComposable
        get() = RoundedCornerShape(LocalRadii.current.small)
    val sheetTop: RoundedCornerShape
        @Composable @ReadOnlyComposable
        get() = LocalRadii.current.sheet.let { RoundedCornerShape(topStart = it, topEnd = it) }
    val bar = RoundedCornerShape(3.dp)
    val full = RoundedCornerShape(percent = 50)
}

/** Control and row sizes. Touch targets are at least 48 dp for anything tappable. */
object Sizes {
    /**
     * Content at least this wide shows a list beside the page it opened: two phone widths, so a 10-inch tablet in
     * portrait with the rail splits. Narrower, the list would be a column of truncated titles.
     */
    val twoPaneMin = 720.dp

    /** The narrowest the list pane gets beside an open page: a phone's width, which rows are laid out for. */
    val listPaneMin = 360.dp

    /** The widest a markdown table cell grows before it ends with an ellipsis. */
    val tableCellMax = 240.dp
    val imagePlaceholder = 160.dp
    val touchTarget = 48.dp
    val control = 44.dp
    val listRow = 56.dp
    val taskRow = 56.dp
    val navRailWidth = 80.dp
    val sidebarWidth = 248.dp
    val tabBarHeight = 64.dp
    val fab = 56.dp

    /** The one-line offline / server status at the top of the content. */
    val statusChip = 28.dp

    /** The dot of a status line, and of an account with something waiting. */
    val dot = 8.dp

    /** Space a list leaves below its last row so the + button (56 dp plus its 16 dp margins) never covers it. */
    val fabClearance = 88.dp
    val statusIcon = 18.dp
    val statusIconTitle = 22.dp
    val statusIconChip = 12.dp
    val hairline = 1.dp
    val focusRing = 2.dp
    val sheetGrab = 36.dp
    val contentMaxWidth = 720.dp
    val formMaxWidth = 480.dp

    /** The scrolling list inside a picker sheet, so its search box stays in view. */
    val sheetList = 420.dp

    /** The Menu sheet's tallest; a short window (a phone on its side) caps it lower, see [MENU_SHEET_SHARE]. */
    val menuSheetMax = 480.dp

    /** A step's number column ("12 of 40"), so the step titles line up. */
    val stepPositionMin = 56.dp

    /** A board lane: at most this wide, and an empty lane at least this wide so its drop target can be hit. */
    val boardLaneMax = 320.dp
    val boardLaneMin = 120.dp

    /** The item page's notes editor: room kept for the header and buttons, and the least it shrinks to. */
    val editorReserve = 220.dp
    val editorMin = 120.dp

    /** A chat message's widest, so lines stay readable on a tablet. */
    val chatBubbleMax = 560.dp

    /** How far a message is pulled sideways to reply to it. */
    val replyPull = 72.dp

    /** The chat composer's round Send button. */
    val sendButton = 40.dp

    /** An icon one step up from the default 16 dp: Send, a star. */
    val iconMd = 20.dp

    /** The currency box beside a money amount ("EUR"). */
    val currencyField = 96.dp
}

/** The share of the window height the Menu sheet may take. */
const val MENU_SHEET_SHARE = 0.7f

/**
 * Breakpoints in dp, the web's widths (`NM.BREAKPOINTS`, pinned by test_android_breakpoints_match_web.py): phone below
 * [MEDIUM], navigation rail from [MEDIUM], sidebar from [WIDE] unless the window is shorter than [SHORT_HEIGHT] (a
 * phone or tablet on its side), which keeps the rail.
 */
object Breakpoints {
    const val MEDIUM = 600
    const val WIDE = 1200
    const val SHORT_HEIGHT = 480
}
