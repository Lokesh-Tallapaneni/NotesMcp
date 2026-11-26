package app.notesmcp.android.data.repository

import app.notesmcp.android.core.connectivity.ConnectivityMonitor
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.remote.FileApi
import app.notesmcp.android.domain.attachment.AttachmentKinds
import app.notesmcp.android.domain.model.ItemAttachment
import java.io.File

/**
 * Attachment files kept in the app's cache folder ([root], wiped on sign-out). A file is downloaded once with the
 * key in the request header, written under a sanitised name, and read from the cache afterwards and while offline.
 */
class AttachmentFiles(private val api: FileApi, private val connectivity: ConnectivityMonitor, private val root: File) {
    /** Where [attachment] lives in the cache, downloaded or not. */
    fun fileFor(attachment: ItemAttachment): File =
        File(File(root, AttachmentKinds.safeFileName(attachment.id)), AttachmentKinds.safeFileName(attachment.name))

    /** The cached copy, if a complete one is there. */
    fun cached(attachment: ItemAttachment): File? = fileFor(attachment).takeIf { it.isFile && it.length() > 0 }

    /** The cached copy, else a download; offline with nothing cached is [AppError.Offline]. */
    suspend fun get(attachment: ItemAttachment, onProgress: (Long, Long?) -> Unit): AppResult<File> {
        cached(attachment)?.let { return AppResult.Success(it) }
        if (!connectivity.isOnline) return AppResult.Failure(AppError.Offline)
        if (attachment.sizeBytes > AttachmentKinds.MAX_BYTES) {
            return AppResult.Failure(AppError.TooLarge(AttachmentKinds.MAX_BYTES))
        }
        val target = fileFor(attachment)
        val part = File(target.parentFile, target.name + PART_SUFFIX)
        return when (val result = api.downloadAttachment(attachment.id, part, AttachmentKinds.MAX_BYTES, onProgress)) {
            is AppResult.Failure -> result
            is AppResult.Success -> if (part.renameTo(target)) {
                AppResult.Success(target)
            } else {
                AppResult.Failure(AppError.BadResponse("could not keep the file"))
            }
        }
    }

    /** A picture shown inside a note: `attachment:<id>` or a web address (fetched by the server), cached by name. */
    suspend fun noteImage(url: String): AppResult<File> {
        val target =
            File(File(root, NOTE_IMAGES), AttachmentKinds.safeFileName(url.hashCode().toUInt().toString(HEX_RADIX)))
        if (target.isFile && target.length() > 0) return AppResult.Success(target)
        if (!connectivity.isOnline) return AppResult.Failure(AppError.Offline)
        target.parentFile?.mkdirs()
        val part = File(target.parentFile, target.name + PART_SUFFIX)
        val attachment = ATTACHMENT_REF.matchEntire(url)?.groupValues?.get(1)
        val result = if (attachment != null) {
            api.downloadAttachmentImage(attachment, part, AttachmentKinds.MAX_BYTES)
        } else {
            api.downloadRemoteImage(url, part, AttachmentKinds.MAX_BYTES)
        }
        return when (result) {
            is AppResult.Failure -> result
            is AppResult.Success -> if (part.renameTo(target)) {
                AppResult.Success(target)
            } else {
                AppResult.Failure(AppError.BadResponse("could not keep the image"))
            }
        }
    }

    /** Removes every cached file (sign-out). */
    fun clear() {
        root.deleteRecursively()
    }

    private companion object {
        const val PART_SUFFIX = ".part"
        const val NOTE_IMAGES = "note-images"
        const val HEX_RADIX = 16
        val ATTACHMENT_REF = Regex("^attachment:([A-Za-z0-9]{8,40})$")
    }
}
