package app.notesmcp.android.ui.common

import androidx.compose.runtime.staticCompositionLocalOf
import java.time.LocalDate
import java.time.ZoneId

/**
 * Opens the quick-add sheet as a task (true), a note (false) or either (null), as the screen lists them, with
 * [projectId] already chosen when it is opened from that project's page and [text] already typed (a search that
 * found nothing offers to create it).
 */
fun interface QuickAddLauncher {
    fun open(asTask: Boolean?, projectId: String?, text: String?)

    fun open(asTask: Boolean?, projectId: String?) = open(asTask, projectId, null)

    fun open(asTask: Boolean?) = open(asTask, null, null)
}

/** The quick-add launcher, or null when the key cannot write: empty states offer "Add" only when it works. */
val LocalQuickAdd = staticCompositionLocalOf<QuickAddLauncher?> { null }

/** Opens Search from a page header; null on Search itself, where the icon would lead nowhere. */
val LocalOpenSearch = staticCompositionLocalOf<(() -> Unit)?> { null }

/** Opens Search with the given text: a list that read only part of the server offers the full search. */
val LocalSearchFor = staticCompositionLocalOf<((String) -> Unit)?> { null }

/** The server's time zone, so a due or changed time shows the server's day as the lists do (null: as written). */
val LocalServerZone = staticCompositionLocalOf<ZoneId?> { null }

/** The day rows call "Today" (null: the current day in the server's zone). Tests pin it. */
val LocalRowToday = staticCompositionLocalOf<LocalDate?> { null }
