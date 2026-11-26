package app.notesmcp.android.ui.common

import android.graphics.Bitmap
import androidx.compose.runtime.staticCompositionLocalOf

/** Loads the picture a note shows on a line of its own; null when it cannot be had (offline, refused, not an image). */
fun interface NoteImageLoader {
    suspend fun load(url: String): Bitmap?
}

val LocalNoteImages = staticCompositionLocalOf<NoteImageLoader?> { null }

/** Opens the attachment a note names as `[text](attachment:<id>)`: its id and the link text, which is its file name. */
val LocalAttachmentLinks = staticCompositionLocalOf<((id: String, name: String) -> Unit)?> { null }

private val ATTACHMENT_LINK = Regex("^attachment:([A-Za-z0-9]{8,40})$")

/** The attachment id inside an `attachment:<id>` link, or null for any other link. */
fun attachmentIdOf(link: String): String? = ATTACHMENT_LINK.matchEntire(link.trim())?.groupValues?.get(1)
