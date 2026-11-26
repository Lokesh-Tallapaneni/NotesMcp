package app.notesmcp.android.ui.common

import androidx.compose.runtime.staticCompositionLocalOf

/** Opens a `[[wiki link]]` by the title it names; null where links cannot be followed (they show as plain text). */
val LocalWikiLinks = staticCompositionLocalOf<((String) -> Unit)?> { null }
