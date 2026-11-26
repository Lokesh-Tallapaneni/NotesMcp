package app.notesmcp.android.domain.attachment

import java.util.Locale

/** How the in-app viewer shows a file. Markup that could run (HTML, SVG, XML) is never rendered, only shown as text. */
enum class AttachmentKind {
    IMAGE,
    PDF,
    MARKDOWN,
    TEXT,

    /** HTML, SVG and other markup: shown as plain text with a warning, never rendered. */
    MARKUP,

    /** Anything else (docx, zip, unknown): a file card with Open with and Share. */
    OTHER
}

/** Picks the viewer for a file from its name and type, and holds the viewer's size limits. */
object AttachmentKinds {
    /** The server's own upload limit (5 MiB); a download larger than this is refused. */
    const val MAX_BYTES: Long = 5L * 1024 * 1024

    /** Text is shown up to this many bytes; the rest stays in the file for Open with. */
    const val TEXT_PREVIEW_BYTES: Int = 256 * 1024

    /** The longest image side decoded on the phone; larger images are downsampled to fit. */
    const val IMAGE_MAX_SIDE: Int = 2048

    private val IMAGE = setOf("png", "jpg", "jpeg", "gif", "webp", "bmp", "heic", "heif")
    private val MARKDOWN = setOf("md", "markdown")
    private val TEXT = setOf(
        "txt", "log", "csv", "tsv", "json", "yaml", "yml", "toml", "ini", "kt", "kts", "java", "py", "js", "ts",
        "go", "rs", "c", "h", "cpp", "swift", "sh", "sql", "gradle", "properties"
    )
    private val MARKUP = setOf("html", "htm", "xhtml", "svg", "xml", "mhtml")

    /** The kind for [fileName] and the server's [mimeType]; the riskier reading wins (an .html "image" is markup). */
    fun of(fileName: String, mimeType: String): AttachmentKind {
        val ext = fileName.substringAfterLast('.', "").lowercase(Locale.ROOT)
        val mime = mimeType.lowercase(Locale.ROOT)
        return when {
            isMarkup(ext, mime) -> AttachmentKind.MARKUP
            isImage(ext, mime) -> AttachmentKind.IMAGE
            ext == "pdf" || mime == "application/pdf" -> AttachmentKind.PDF
            ext in MARKDOWN || mime == "text/markdown" -> AttachmentKind.MARKDOWN
            isText(ext, mime) -> AttachmentKind.TEXT
            else -> AttachmentKind.OTHER
        }
    }

    /**
     * The kind the first bytes of a file prove (PDF, PNG, JPEG, GIF, WebP: the types the server recognises), for a
     * file whose name and type say nothing, such as one opened from a note's `attachment:` link. Null when unknown.
     */
    fun sniff(head: ByteArray): AttachmentKind? = when {
        head.startsWith(PDF_MAGIC) -> AttachmentKind.PDF
        head.startsWith(PNG_MAGIC) || head.startsWith(GIF_MAGIC) || head.startsWith(JPEG_MAGIC) -> AttachmentKind.IMAGE
        head.startsWith(RIFF_MAGIC) &&
            head.size >= WEBP_END &&
            head.copyOfRange(WEBP_AT, WEBP_END).contentEquals(WEBP_MAGIC) ->
            AttachmentKind.IMAGE
        else -> null
    }

    private fun ByteArray.startsWith(prefix: ByteArray): Boolean =
        size >= prefix.size && prefix.indices.all { this[it] == prefix[it] }

    private val PDF_MAGIC = "%PDF-".toByteArray()
    private val GIF_MAGIC = "GIF8".toByteArray()
    private val RIFF_MAGIC = "RIFF".toByteArray()
    private val WEBP_MAGIC = "WEBP".toByteArray()
    private val PNG_MAGIC = byteArrayOf(0x89.toByte(), 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A)
    private val JPEG_MAGIC = byteArrayOf(0xFF.toByte(), 0xD8.toByte(), 0xFF.toByte())
    private const val WEBP_AT = 8
    private const val WEBP_END = 12

    private fun isMarkup(ext: String, mime: String) =
        ext in MARKUP || "html" in mime || "svg" in mime || mime.endsWith("/xml")

    private fun isImage(ext: String, mime: String) = ext in IMAGE || (mime.startsWith("image/") && ext !in TEXT)

    private fun isText(ext: String, mime: String) =
        ext in TEXT || mime.startsWith("text/") || mime == "application/json"

    /** The power-of-two sample size that brings the longer side of [width] x [height] within [IMAGE_MAX_SIDE]. */
    fun sampleSize(width: Int, height: Int, maxSide: Int = IMAGE_MAX_SIDE): Int {
        var sample = 1
        while (maxOf(width, height) / sample > maxSide) sample *= 2
        return sample
    }

    /** A file name that is safe as a single path segment in the cache (no separators, no leading dots). */
    fun safeFileName(name: String): String =
        name.replace(Regex("[\\\\/:*?\"<>|\\u0000-\\u001f]"), "_").trimStart('.').take(MAX_NAME).ifBlank { "file" }

    private const val MAX_NAME = 120
}
