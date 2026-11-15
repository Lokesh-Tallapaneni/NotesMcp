package app.notesmcp.android.ui.feature.item

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import app.notesmcp.android.domain.edit.MAX_ATTACHMENT_BYTES
import java.io.IOException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** A file the user chose, read into memory. */
sealed interface PickedFile {
    class Ready(val name: String, val bytes: ByteArray) : PickedFile

    data object TooBig : PickedFile

    data object Unreadable : PickedFile
}

private const val FALLBACK_NAME = "attachment"

/** Reads the chosen file off the main thread, refusing anything over the 5 MiB the server accepts. */
suspend fun readPicked(context: Context, uri: Uri): PickedFile = withContext(Dispatchers.IO) {
    try {
        val resolver = context.contentResolver
        val name = resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use {
            if (it.moveToFirst()) it.getString(0) else null
        } ?: FALLBACK_NAME
        val stream = resolver.openInputStream(uri) ?: return@withContext PickedFile.Unreadable
        stream.use {
            val bytes = it.readNBytes(MAX_ATTACHMENT_BYTES + 1)
            if (bytes.size > MAX_ATTACHMENT_BYTES) PickedFile.TooBig else PickedFile.Ready(name, bytes)
        }
    } catch (_: IOException) {
        PickedFile.Unreadable
    } catch (_: SecurityException) {
        PickedFile.Unreadable
    }
}
