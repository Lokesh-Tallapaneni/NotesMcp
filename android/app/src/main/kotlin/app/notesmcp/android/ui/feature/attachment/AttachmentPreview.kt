package app.notesmcp.android.ui.feature.attachment

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import androidx.exifinterface.media.ExifInterface
import app.notesmcp.android.domain.attachment.AttachmentKind
import app.notesmcp.android.domain.attachment.AttachmentKinds
import app.notesmcp.android.domain.format.Markdown
import app.notesmcp.android.domain.format.MarkdownBlock
import java.io.File
import java.io.IOException

/** What the viewer draws for a downloaded file. HTML and SVG only ever arrive here as [Text] with [Text.markup]. */
sealed interface AttachmentPreview {
    data class Image(val bitmap: Bitmap) : AttachmentPreview

    data class Pdf(val file: File) : AttachmentPreview

    /** [truncated]: only the first [AttachmentKinds.TEXT_PREVIEW_BYTES] are shown; Open with has the rest. */
    data class Text(val lines: List<String>, val truncated: Boolean, val markup: Boolean) : AttachmentPreview

    data class Markdown(val blocks: List<MarkdownBlock>, val truncated: Boolean) : AttachmentPreview

    /** No preview: the file card with Open with and Share. [unreadable] when an image or text could not be read. */
    data class Card(val unreadable: Boolean = false) : AttachmentPreview
}

/** Reads [file] for the viewer. Blocking: call it on a background dispatcher. */
fun previewOf(file: File, kind: AttachmentKind): AttachmentPreview = try {
    readPreview(file, if (kind == AttachmentKind.OTHER) sniffedKind(file) ?: kind else kind)
} catch (_: IOException) {
    AttachmentPreview.Card(unreadable = true)
}

/** What a file's first bytes prove it is, for files whose name and type said nothing. */
private fun sniffedKind(file: File): AttachmentKind? =
    AttachmentKinds.sniff(file.inputStream().use { it.readNBytesCompat(SNIFF_BYTES) })

private const val SNIFF_BYTES = 12

private fun readPreview(file: File, kind: AttachmentKind): AttachmentPreview = when (kind) {
    AttachmentKind.IMAGE -> decodeImage(file)?.let { AttachmentPreview.Image(it) } ?: AttachmentPreview.Card(true)
    AttachmentKind.PDF -> AttachmentPreview.Pdf(file)
    AttachmentKind.MARKDOWN -> readText(file).let { (text, cut) ->
        AttachmentPreview.Markdown(Markdown.blocks(text), cut)
    }
    AttachmentKind.TEXT, AttachmentKind.MARKUP -> readText(file).let { (text, cut) ->
        AttachmentPreview.Text(text.lines(), cut, markup = kind == AttachmentKind.MARKUP)
    }
    AttachmentKind.OTHER -> AttachmentPreview.Card()
}

/** The first preview-limit bytes as UTF-8 (bad bytes become a replacement mark), and whether more was left out. */
private fun readText(file: File): Pair<String, Boolean> {
    val limit = AttachmentKinds.TEXT_PREVIEW_BYTES
    val bytes = file.inputStream().use { it.readNBytesCompat(limit + 1) }
    val cut = bytes.size > limit
    return String(if (cut) bytes.copyOf(limit) else bytes, Charsets.UTF_8) to cut
}

private fun java.io.InputStream.readNBytesCompat(max: Int): ByteArray {
    val out = java.io.ByteArrayOutputStream()
    val buffer = ByteArray(READ_BUFFER)
    while (out.size() < max) {
        val count = read(buffer, 0, minOf(buffer.size, max - out.size()))
        if (count < 0) break
        out.write(buffer, 0, count)
    }
    return out.toByteArray()
}

/** Bounds first, then a power-of-two sample so the longer side fits the limit, then the camera's rotation. */
internal fun decodeImage(file: File): Bitmap? {
    val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeFile(file.path, bounds)
    if (bounds.outWidth <= 0 || bounds.outHeight <= 0) return null
    val options = BitmapFactory.Options().apply {
        inSampleSize = AttachmentKinds.sampleSize(bounds.outWidth, bounds.outHeight)
    }
    val bitmap = BitmapFactory.decodeFile(file.path, options) ?: return null
    return turnedUpright(bitmap, file)
}

/** [bitmap] turned the way the camera's EXIF says it was held; the unturned copy is freed at once. */
private fun turnedUpright(bitmap: Bitmap, file: File): Bitmap {
    val degrees = when (ExifInterface(file.path).getAttributeInt(ExifInterface.TAG_ORIENTATION, 0)) {
        ExifInterface.ORIENTATION_ROTATE_90 -> QUARTER
        ExifInterface.ORIENTATION_ROTATE_180 -> HALF
        ExifInterface.ORIENTATION_ROTATE_270 -> THREE_QUARTERS
        else -> return bitmap
    }
    val turn = Matrix().apply { postRotate(degrees) }
    val turned = Bitmap.createBitmap(bitmap, 0, 0, bitmap.width, bitmap.height, turn, true)
    // Freed now rather than at the next collection, so a large photo does not hold two copies.
    if (turned !== bitmap) bitmap.recycle()
    return turned
}

private const val READ_BUFFER = 16 * 1024
private const val QUARTER = 90f
private const val HALF = 180f
private const val THREE_QUARTERS = 270f
