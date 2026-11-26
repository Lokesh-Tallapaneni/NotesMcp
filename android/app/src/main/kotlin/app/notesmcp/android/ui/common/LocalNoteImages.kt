package app.notesmcp.android.ui.common

import android.graphics.Bitmap
import androidx.compose.runtime.staticCompositionLocalOf

/** Loads the picture a note shows on a line of its own; null when it cannot be had (offline, refused, not an image). */
fun interface NoteImageLoader {
    suspend fun load(url: String): Bitmap?
}

val LocalNoteImages = staticCompositionLocalOf<NoteImageLoader?> { null }
