package app.notesmcp.android.ui.common

import androidx.compose.runtime.Composable
import androidx.compose.runtime.ReadOnlyComposable
import androidx.compose.ui.platform.LocalConfiguration
import app.notesmcp.android.ui.designsystem.tokens.Breakpoints

/** Layouts adapt to the width of the window, never to the kind of device (spec 11.6). */
enum class WindowSize {
    /** Under 600 dp: one column with a bottom bar. */
    COMPACT,

    /** 600 dp to 840 dp: a navigation rail beside the content. */
    MEDIUM,

    /** 840 dp and wider: a persistent sidebar. */
    EXPANDED;

    companion object {
        fun fromWidthDp(widthDp: Int): WindowSize = when {
            widthDp >= Breakpoints.EXPANDED -> EXPANDED
            widthDp >= Breakpoints.MEDIUM -> MEDIUM
            else -> COMPACT
        }

        /**
         * A short window (a phone on its side) gets the rail even when it is wide: the sidebar and a header would
         * leave too little height for the list.
         */
        fun of(widthDp: Int, heightDp: Int): WindowSize {
            val byWidth = fromWidthDp(widthDp)
            return if (byWidth == EXPANDED && heightDp < Breakpoints.SHORT_HEIGHT) MEDIUM else byWidth
        }
    }
}

@Composable
@ReadOnlyComposable
fun currentWindowSize(): WindowSize =
    LocalConfiguration.current.let { WindowSize.of(it.screenWidthDp, it.screenHeightDp) }
