package app.notesmcp.android.ui.common

import androidx.compose.runtime.staticCompositionLocalOf

/** The item open beside the list in two-pane layouts, so the list can mark its row; null on a phone. */
val LocalOpenItem = staticCompositionLocalOf<String?> { null }
