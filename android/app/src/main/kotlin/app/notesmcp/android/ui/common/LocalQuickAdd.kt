package app.notesmcp.android.ui.common

import androidx.compose.runtime.staticCompositionLocalOf
import java.time.ZoneId

/** Opens the quick-add sheet, or null when the key cannot write: empty states offer "Add" only when it works. */
val LocalQuickAdd = staticCompositionLocalOf<(() -> Unit)?> { null }

/** Opens Search from a page header; null on Search itself, where the icon would lead nowhere. */
val LocalOpenSearch = staticCompositionLocalOf<(() -> Unit)?> { null }

/** Opens Search with the given text: a list that read only part of the server offers the full search. */
val LocalSearchFor = staticCompositionLocalOf<((String) -> Unit)?> { null }

/** The server's time zone, so a due or changed time shows the server's day as the lists do (null: as written). */
val LocalServerZone = staticCompositionLocalOf<ZoneId?> { null }
