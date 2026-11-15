package app.notesmcp.android.ui.feature.item

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import app.notesmcp.android.domain.edit.MAX_ATTACHMENT_BYTES
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** A file the user chose, read into memory. */
sealed interface PickedFile {
    class Ready(val name: String, val bytes: ByteArray) : PickedFile

    data object TooBig : PickedFile

    data object Unreadable : PickedFile
}

private const val FALLBACK_NAME = "attachment"
private const val CHUNK_BYTES = 8 * 1024

/** At most [limit] bytes from the stream. InputStream.readNBytes(int) needs Android 13 and the app supports 8. */
internal fun InputStream.readUpTo(limit: Int): ByteArray {
    val out = ByteArrayOutputStream()
    val chunk = ByteArray(CHUNK_BYTES)
    var remaining = limit
    while (remaining > 0) {
        val read = read(chunk, 0, minOf(chunk.size, remaining))
        if (read < 0) break
        out.write(chunk, 0, read)
        remaining -= read
    }
    return out.toByteArray()
}

/** Reads the chosen file off the main thread, refusing anything over the 5 MiB the server accepts. */
suspend fun readPicked(context: Context, uri: Uri): PickedFile = withContext(Dispatchers.IO) {
    try {
        val resolver = context.contentResolver
        val name = resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use {
            if (it.moveToFirst()) it.getString(0) else null
        } ?: FALLBACK_NAME
        val stream = resolver.openInputStream(uri) ?: return@withContext PickedFile.Unreadable
        stream.use {
            val bytes = it.readUpTo(MAX_ATTACHMENT_BYTES + 1)
            if (bytes.size > MAX_ATTACHMENT_BYTES) PickedFile.TooBig else PickedFile.Ready(name, bytes)
        }
    } catch (_: IOException) {
        PickedFile.Unreadable
    } catch (_: SecurityException) {
        PickedFile.Unreadable
    }
}
